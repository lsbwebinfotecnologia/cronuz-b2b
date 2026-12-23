'use client';

import React, { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import {
  Ticket,
  Upload,
  MonitorSmartphone,
  FileSpreadsheet,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  Search,
  Plus,
  Trash2,
  RefreshCw,
  ArrowRight,
  ArrowLeft,
  Save,
  Send,
  Layers,
  UserPlus,
  Building2,
  CreditCard,
  History,
  ChevronDown,
  ChevronUp,
  Sparkles,
  Check,
  Loader2,
  FileCheck2,
  Calendar,
  FlaskConical,
  Lock,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken, getUser } from '@/lib/auth';
import { CurrencyInput } from '@/components/CurrencyInput';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024; // 10 MB

// ── Types ────────────────────────────────────────────────────────────────────

interface BranchInfo {
  id: number;
  nome: string;
  cnpj?: string | null;
  cod_empresa: number;
  cod_filial: number;
  cod_local?: string | null;
  uf?: string | null;
}

interface HorusPDVConfig {
  cod_empresa: number;
  cod_filial: number;
  nom_filial: string;
  cod_pdve: number;
  nom_pdve: string;
  num_caixa: number;
  tpo_conf: string;
  cod_pdv: number | null;
  desc_pdv: string;
  nf_serieparam: number | null;
  desc_serieparam: string;
  cod_local: number | null;
  nom_local: string;
  default_cod_cli: number;
  default_nom_cli: string;
  cod_natureza: string;
  valida_saldo: boolean;
  sta_ger_crec: boolean;
  ready: boolean;
}

interface HorusPaymentMethod {
  cod_forma: number;
  nom_forma: string;
  habilita_pdv: boolean;
  habilita_tef: boolean;
  canonical: string;
}

interface EventTemplate {
  id: number;
  name: string;
  mode: string;
  sheet_name?: string | null;
  payment_sheet_name?: string | null;
  header_row: number;
  column_mapping: Record<string, any>;
  payment_mapping: Record<string, any>;
  rules_config?: Record<string, any>;
  default_pdve_code?: number | null;
  default_customer_code?: number | null;
}

interface POSSessionSummary {
  id: number;
  code: string;
  title: string;
  status: string;
  total_sales_count: number;
  total_sales_amount: number;
  closed_sales_count?: number;
  pending_sales_count?: number;
  closed_amount?: number;
  pending_amount?: number;
  closing_status?: 'OPEN' | 'PARTIAL' | 'CLOSED' | 'EMPTY';
  first_sale_date?: string | null;
  last_sale_date?: string | null;
  opened_at?: string | null;
  closed_at?: string | null;
}

interface POSPeriodDay {
  date: string;
  total_sales: number;
  total_amount: number;
  closed_sales: number;
  closed_amount: number;
  pending_sales: number;
  pending_amount: number;
  status: 'OPEN' | 'PARTIAL' | 'CLOSED';
  batch_ids: number[];
}

interface POSPeriodStatusData {
  session: { id: number; code: string; title: string; status: string };
  period_summary: {
    total_sales: number;
    total_amount: number;
    closed_sales: number;
    closed_amount: number;
    pending_sales: number;
    pending_amount: number;
    status: 'OPEN' | 'PARTIAL' | 'CLOSED' | 'EMPTY';
  };
  days: POSPeriodDay[];
}

interface HorusCustomer {
  cod_cli: number;
  nom_cli: string;
  cpf?: string | null;
  cnpj?: string | null;
  email?: string | null;
  sta_aprov_fin?: string | null;
}

interface ItemDivergence {
  level: 'ERROR' | 'WARNING';
  code: string;
  message: string;
}

interface ValidatedItem {
  row_id: string;
  row_number: number;
  isbn: string;
  description: string;
  source_description?: string;
  cod_item: number | null;
  quantity: number;
  horus_cover_price: number;
  gross_unit: number;
  unit_net: number;
  gross_total: number;
  discount_total: number;
  net_total: number;
  saldo_local: number;
  saldo_filial: number;
  coupon_ref?: string | null;
  sale_date?: string | null;
  payment_method?: string | null;
  installments?: number | null;
  source_pos_sale_id?: number | null;
  status: 'OK' | 'WARNING' | 'ERROR';
  divergences: ItemDivergence[];
  financial_adjustment_delta?: number;
}

interface PaymentSummaryEntry {
  id: string;
  cod_forma: number;
  nom_forma: string;
  amount: number;
  installments: number;
  first_due_days: number;
  interval_days: number;
  base_date: string;
}

interface PlannedPayment {
  cod_forma: number;
  nom_forma: string;
  canonical?: string | null;
  installment: number;
  installments_total: number;
  due_date: string;
  amount: number;
}

interface PlannedCouponItem {
  cod_item: number;
  isbn: string;
  description: string;
  quantity: number;
  vlr_bruto_item: number;
  vlr_desconto_item: number;
  vlr_liquido_item: number;
  vlr_total_liquido: number;
}

interface PlannedCoupon {
  coupon_seq: number;
  source_coupon_ref?: string | null;
  source_pos_sale_id?: number | null;
  sale_date: string;
  items: PlannedCouponItem[];
  items_count: number;
  total_qty: number;
  subtotal_gross: number;
  total_discount: number;
  total_net: number;
  payments: PlannedPayment[];
  payments_total: number;
}

interface StageErrorInfo {
  stage: string;
  severity: 'error' | 'warning';
  title: string;
  summary: string;
  causes: string[];
  action: string;
  safetyNote: string;
  isWriteHorus?: boolean;
  technical?: string;
}

// ── Formatters ───────────────────────────────────────────────────────────────

function fmtBRL(val: number | undefined | null): string {
  return (val ?? 0).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

function fmtDateBR(iso?: string | null): string {
  if (!iso) return '—';
  const clean = iso.slice(0, 10);
  const parts = clean.split('-');
  if (parts.length === 3) return `${parts[2]}/${parts[1]}/${parts[0]}`;
  return iso;
}

function fmtTimeBR(iso?: string | null): string {
  if (!iso) return '';
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    return d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

function getPosClosingDraftKey(): string {
  try {
    const u = getUser();
    const cid = u?.company_id || 'default';
    return `cronuz_evt_closing_pos_draft_v1_${cid}`;
  } catch {
    return 'cronuz_evt_closing_pos_draft_v1_default';
  }
}

function todayISO(): string {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

export default function HorusFechamentoEventosPage() {
  const [mainTab, setMainTab] = useState<'wizard' | 'history'>('wizard');
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);

  // Contexto do Horus & Cronuz
  const [loadingContext, setLoadingContext] = useState(true);
  const [contextError, setContextError] = useState<string | null>(null);
  const [branches, setBranches] = useState<BranchInfo[]>([]);
  const [pdvs, setPdvs] = useState<HorusPDVConfig[]>([]);
  const [paymentMethods, setPaymentMethods] = useState<HorusPaymentMethod[]>([]);
  const [templates, setTemplates] = useState<EventTemplate[]>([]);
  const [posSessions, setPosSessions] = useState<POSSessionSummary[]>([]);

  // Barra de carregamento por etapa + Diagnóstico persistente de erros
  const [progressActive, setProgressActive] = useState(false);
  const [progressPercent, setProgressPercent] = useState(0);
  const [progressLabel, setProgressLabel] = useState('');
  const [stageError, setStageError] = useState<StageErrorInfo | null>(null);
  const uploadedFileSnapshotRef = useRef<{ blob: Blob; name: string } | null>(null);
  // Persistência automática de progresso exclusiva para fechamentos originados no PDV B2B Cronuz
  const draftHydratedRef = useRef(false);
  const [posDraftSavedAt, setPosDraftSavedAt] = useState<string | null>(null);
  const [posDraftRestoredBanner, setPosDraftRestoredBanner] = useState<{
    savedAt: string;
    step: number;
    title: string;
  } | null>(null);

  // Etapa 1: Origem
  const [sourceType, setSourceType] = useState<'CRONUZ_POS' | 'SPREADSHEET_CONSOLIDATED' | 'SPREADSHEET_INDIVIDUAL'>('SPREADSHEET_CONSOLIDATED');
  const [eventTitle, setEventTitle] = useState('');
  const [eventBaseDate, setEventBaseDate] = useState(todayISO());

  // Origem A: PDV Cronuz
  const [selectedSessionId, setSelectedSessionId] = useState<string>('');
  const [posDateFrom, setPosDateFrom] = useState('');
  const [posDateTo, setPosDateTo] = useState('');
  const [includeAlreadySent, setIncludeAlreadySent] = useState(false);
  const [posClosingMode, setPosClosingMode] = useState<'INDIVIDUAL' | 'AUTO_CAP'>('INDIVIDUAL');
  const [posPeriodStatus, setPosPeriodStatus] = useState<POSPeriodStatusData | null>(null);
  const [loadingPosPeriod, setLoadingPosPeriod] = useState(false);
  const [loadedPosSaleIds, setLoadedPosSaleIds] = useState<number[]>([]);
  const [posPaymentsOverview, setPosPaymentsOverview] = useState<
    { label: string; canonical: string; installments: number; count: number; amount: number }[]
  >([]);
  const [posOriginalDetectedPayments, setPosOriginalDetectedPayments] = useState<
    { label: string; canonical: string; installments?: number; sale_date?: string; amount: number }[]
  >([]);
  const [showCronuzFinancialAdjust, setShowCronuzFinancialAdjust] = useState(false);
  const [showCronuzMethodMapOverride, setShowCronuzMethodMapOverride] = useState(false);

  // Origem B/C: Planilha
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);
  const [inspectData, setInspectData] = useState<any | null>(null);
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>('');
  const [sheetName, setSheetName] = useState<string>('');
  const [paymentSheetName, setPaymentSheetName] = useState<string>('');
  const [headerRow, setHeaderRow] = useState<number>(1);
  const [colMapping, setColMapping] = useState<Record<string, any>>({
    isbn: '',
    quantity: '',
    net_value: '',
    net_value_type: 'TOTAL',
    gross_value: '',
    gross_value_type: 'TOTAL',
    description: '',
    returned_qty: '',
    coupon_ref: '',
    sale_date: '',
    payment_method: '',
    installments: '',
  });
  const [savingTemplate, setSavingTemplate] = useState(false);
  const [newTemplateName, setNewTemplateName] = useState('');
  const [showSaveTemplateBox, setShowSaveTemplateBox] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Etapa 2: Itens validados e divergências
  const [items, setItems] = useState<ValidatedItem[]>([]);
  const [individualSales, setIndividualSales] = useState<any[]>([]);
  const [itemFilter, setItemFilter] = useState<'ALL' | 'ERROR' | 'WARNING' | 'OK'>('ALL');
  const [itemSearch, setItemSearch] = useState('');
  const [itemsDirty, setItemsDirty] = useState(false);
  // Ajuste inteligente pelo Financeiro Efetivado (Etapa 2)
  const [effectiveFinancialTarget, setEffectiveFinancialTarget] = useState<number>(0);
  const [adjustmentStrategy, setAdjustmentStrategy] = useState<'SMART_RANDOM' | 'SMART_PROPORTIONAL'>('SMART_RANDOM');
  const [preAdjustmentItems, setPreAdjustmentItems] = useState<ValidatedItem[] | null>(null);
  const [appliedAdjustmentMeta, setAppliedAdjustmentMeta] = useState<any | null>(null);
  const [applyingTarget, setApplyingTarget] = useState(false);

  // Etapa 3: Destino Horus (PDV, Cliente) + Divisão + Financeiro
  const [selectedPdveCode, setSelectedPdveCode] = useState<number | null>(null);
  const [horusDispatchMode, setHorusDispatchMode] = useState<'AUTO' | 'DIRECT_PDV' | 'ENVIO_CAIXA_CNF'>('AUTO');
  const [selectedCustomer, setSelectedCustomer] = useState<HorusCustomer | null>(null);
  const [customerSearch, setCustomerSearch] = useState('');
  const [customerResults, setCustomerResults] = useState<HorusCustomer[]>([]);
  const [searchingCustomers, setSearchingCustomers] = useState(false);
  const [showCustomerDropdown, setShowCustomerDropdown] = useState(false);

  // Modal criar cliente rápido (modelo cod 1)
  const [showQuickCustomerModal, setShowQuickCustomerModal] = useState(false);
  const [quickCliName, setQuickCliName] = useState('');
  const [quickCliCpf, setQuickCliCpf] = useState('');
  const [quickCliEmail, setQuickCliEmail] = useState('');
  const [creatingQuickCli, setCreatingQuickCli] = useState(false);

  // Regras de divisão e financeiro
  const [maxCouponAmount, setMaxCouponAmount] = useState<number>(10000);
  const [splitMode, setSplitMode] = useState<'AUTO_CAP' | 'FIXED_COUNT' | 'INDIVIDUAL'>('AUTO_CAP');
  const [requestedCouponCount, setRequestedCouponCount] = useState<number>(3);
  const [paymentsSummary, setPaymentsSummary] = useState<PaymentSummaryEntry[]>([]);
  const [paymentMethodMap, setPaymentMethodMap] = useState<Record<string, number>>({});
  const [creditFirstDueDays, setCreditFirstDueDays] = useState<number>(30);
  const [creditIntervalDays, setCreditIntervalDays] = useState<number>(30);

  // Etapa 4: Preview dos Cupons & Resultado
  const [plannedCoupons, setPlannedCoupons] = useState<PlannedCoupon[]>([]);
  const [expandedCouponSeq, setExpandedCouponSeq] = useState<number | null>(1);
  const [commitResult, setCommitResult] = useState<any | null>(null);
  const [committing, setCommitting] = useState(false);
  // Controle individual anti-duplicidade e fila com barra real de carregamento
  const [selectedCouponSeqs, setSelectedCouponSeqs] = useState<number[]>([]);
  const [couponSendState, setCouponSendState] = useState<
    Record<
      number,
      {
        status: 'SENT' | 'FAILED' | 'SKIPPED_DUPLICATE';
        horus_cod_serie?: number | null;
        horus_nf_serie_label?: string | null;
        nro_coo?: number | string | null;
        tpo_serie?: string | null;
        source?: string;
        error_message?: string | null;
      }
    >
  >({});
  const [activeBatchId, setActiveBatchId] = useState<number | null>(null);
  const [sendingSingleSeq, setSendingSingleSeq] = useState<number | null>(null);
  const [syncingCouponsStatus, setSyncingCouponsStatus] = useState(false);
  const [lastHorusSyncAt, setLastHorusSyncAt] = useState<string | null>(null);
  const [savingPaymentMapping, setSavingPaymentMapping] = useState(false);
  const [queueProgress, setQueueProgress] = useState<{
    active: boolean;
    current: number;
    total: number;
    sentOk: number;
    skippedDup: number;
    errors: number;
    currentLabel: string;
  }>({
    active: false,
    current: 0,
    total: 0,
    sentOk: 0,
    skippedDup: 0,
    errors: 0,
    currentLabel: '',
  });
  const cancelQueueRef = useRef(false);

  // Histórico
  const [batches, setBatches] = useState<any[]>([]);
  const [loadingBatches, setLoadingBatches] = useState(false);
  const [expandedBatchId, setExpandedBatchId] = useState<number | null>(null);
  const [removingBatchId, setRemovingBatchId] = useState<number | null>(null);
  const [removingCouponId, setRemovingCouponId] = useState<number | null>(null);

  const authHeaders = useCallback(() => {
    const token = getToken();
    return { Authorization: `Bearer ${token}` };
  }, []);

  const selectedPdv = useMemo(
    () => pdvs.find((p) => p.cod_pdve === selectedPdveCode) || null,
    [pdvs, selectedPdveCode]
  );

  // Exibe TODAS as formas cadastradas na FORMA_PAGTO do Horus (com as habilitadas no PDV primeiro),
  // pois formas nativas como DINHEIRO frequentemente ficam sem flag HABILITA_PDV = 'S' no Horus.
  const pdvPaymentMethods = useMemo(() => {
    const enabled = paymentMethods.filter((m) => m.habilita_pdv);
    const others = paymentMethods.filter((m) => !m.habilita_pdv);
    return [...enabled, ...others];
  }, [paymentMethods]);

  const runWithProgress = async <T,>(steps: { pct: number; label: string }[], fn: () => Promise<T>): Promise<T | undefined> => {
    setProgressActive(true);
    setProgressPercent(steps[0]?.pct ?? 15);
    setProgressLabel(steps[0]?.label ?? 'Processando...');
    let idx = 1;
    const timer = setInterval(() => {
      if (idx < steps.length) {
        setProgressPercent(steps[idx].pct);
        setProgressLabel(steps[idx].label);
        idx += 1;
      }
    }, 650);
    try {
      const res = await fn();
      setProgressPercent(100);
      setProgressLabel('Concluído!');
      return res;
    } catch (err: any) {
      // Rede de segurança final caso algum erro inesperado escape do callback
      const msg = err?.message || 'Erro inesperado durante o processamento.';
      setStageError({
        stage: steps[0]?.label || 'Processamento',
        severity: 'error',
        title: 'Falha inesperada durante a operação',
        summary: msg,
        causes: ['Ocorreu uma falha não tratada durante a comunicação ou leitura dos dados.'],
        action: 'Verifique os detalhes abaixo e tente novamente. Se persistir, acione o suporte com a mensagem técnica.',
        safetyNote: 'Consulte o status da etapa atual antes de repetir o envio.',
        technical: msg,
      });
      toast.error(msg);
      return undefined;
    } finally {
      clearInterval(timer);
      setTimeout(() => {
        setProgressActive(false);
        setProgressPercent(0);
        setProgressLabel('');
      }, 450);
    }
  };

  /**
   * Wrapper 100% seguro para TODAS as chamadas da tela de Fechamento de Eventos:
   *  - Controla timeout via AbortController (evita travamentos infinitos)
   *  - Traduz erros de rede / 504 Gateway Timeout / CORS / arquivo Excel modificado / 401 / 409 / 413 / 502
   *  - Exibe diagnóstico estruturado com causa provável, ação recomendada e garantia de segurança no Horus
   */
  const safeApiFetch = useCallback(
    async <T = any,>(
      url: string,
      options: RequestInit,
      meta: {
        stage: string;
        isUpload?: boolean;
        isWriteHorus?: boolean;
        timeoutMs?: number;
        silentToast?: boolean;
      }
    ): Promise<{ ok: true; data: T } | { ok: false; error: StageErrorInfo }> => {
      const timeoutMs = meta.timeoutMs ?? 120000;
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
      const safetyNote = meta.isWriteHorus
        ? 'ATENÇÃO DE SEGURANÇA: Antes de enviar novamente, abra a aba "Histórico & Status Horus" e clique em "Atualizar Status" para confirmar se algum cupom chegou a ser gravado no Horus e evitar duplicidade.'
        : 'Operação 100% segura: nenhum cupom ou dado financeiro foi gravado no Horus.';

      try {
        const res = await fetch(url, { ...options, signal: controller.signal });
        if (res.ok) {
          const data = (await res.json()) as T;
          setStageError(null);
          return { ok: true, data };
        }

        let serverDetail = '';
        try {
          const text = await res.text();
          try {
            const parsed = JSON.parse(text);
            serverDetail = typeof parsed?.detail === 'string' ? parsed.detail : JSON.stringify(parsed?.detail || parsed);
          } catch {
            serverDetail = text.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 240);
          }
        } catch {
          serverDetail = '';
        }

        let errInfo: StageErrorInfo;
        if (res.status === 401 || res.status === 403) {
          errInfo = {
            stage: meta.stage,
            severity: 'error',
            title: 'Sessão expirada ou acesso sem permissão',
            summary: serverDetail || 'Sua sessão de acesso expirou ou o usuário não possui permissão para esta rotina.',
            causes: [
              'Tempo de sessão expirado no navegador.',
              'Módulo Horus Direct — Fechamento de Eventos não habilitado para este usuário/empresa.',
            ],
            action: 'Atualize a página ou faça login novamente e repita a operação.',
            safetyNote,
            isWriteHorus: meta.isWriteHorus,
            technical: `HTTP ${res.status} — ${url}`,
          };
        } else if (res.status === 413) {
          errInfo = {
            stage: meta.stage,
            severity: 'error',
            title: 'Planilha acima do limite máximo permitido (10 MB)',
            summary: serverDetail || 'O arquivo enviado ultrapassa o teto de 10 MB de proteção do servidor.',
            causes: ['Planilha com muitas abas, imagens embutidas ou excesso de formatação em linhas vazias.'],
            action: 'Salve uma cópia limpa contendo apenas a aba de itens e a aba de pagamentos (ou exporte em .CSV) e envie novamente.',
            safetyNote,
            isWriteHorus: meta.isWriteHorus,
            technical: `HTTP 413 — ${url}`,
          };
        } else if (res.status === 409) {
          errInfo = {
            stage: meta.stage,
            severity: 'warning',
            title: 'Trava de segurança ativada (conflito ou duplicidade)',
            summary: serverDetail || 'O sistema bloqueou a operação para proteger a integridade fiscal e evitar duplicidades.',
            causes: [
              'Venda(s) do PDV B2B já foram enviadas em outro lote anterior.',
              'Ou o cupom no Horus já possui NFC-e/COO emitida e não pode mais ser removido.',
            ],
            action: 'Confira o detalhe acima e valide o histórico na aba "Histórico & Status Horus".',
            safetyNote,
            isWriteHorus: meta.isWriteHorus,
            technical: `HTTP 409 — ${url}`,
          };
        } else if (res.status === 504 || res.status === 502 || res.status === 503) {
          errInfo = {
            stage: meta.stage,
            severity: 'warning',
            title:
              res.status === 504
                ? 'Tempo limite excedido na comunicação com o servidor / Horus (HTTP 504)'
                : `Serviço temporariamente indisponível (HTTP ${res.status})`,
            summary:
              serverDetail ||
              'A consulta ao servidor SQL do Horus levou mais tempo do que o limite de resposta do proxy ou houve instabilidade momentânea.',
            causes: [
              'Planilha com grande volume de linhas/ISBNs exigindo cruzamento extenso no Horus.',
              'Lentidão momentânea ou manutenção no servidor SQL Server do Horus.',
              'Reinício breve da API em produção.',
            ],
            action: meta.isWriteHorus
              ? 'Abra a aba "Histórico & Status Horus" e clique em "Atualizar Status" antes de qualquer nova tentativa.'
              : 'Aguarde 5 a 10 segundos e clique novamente no botão da etapa. Se a planilha tiver milhares de linhas, verifique se há abas ou linhas vazias desnecessárias.',
            safetyNote,
            isWriteHorus: meta.isWriteHorus,
            technical: `HTTP ${res.status} — ${url}${serverDetail ? ` | ${serverDetail}` : ''}`,
          };
        } else if (res.status === 400 || res.status === 422) {
          errInfo = {
            stage: meta.stage,
            severity: 'error',
            title: 'Dados inválidos ou incompletos nesta etapa',
            summary: serverDetail || 'Revise os campos obrigatórios ou o formato dos dados informados.',
            causes: [
              'Coluna obrigatória (ISBN, Quantidade ou Valor Líquido) não encontrada ou vazia na aba selecionada.',
              'Planilha corrompida, protegida por senha ou valores financeiros sem batimento exato.',
            ],
            action: 'Corrija o ponto indicado acima e clique novamente para validar.',
            safetyNote,
            isWriteHorus: meta.isWriteHorus,
            technical: `HTTP ${res.status} — ${url}`,
          };
        } else {
          errInfo = {
            stage: meta.stage,
            severity: 'error',
            title: `Erro no processamento (HTTP ${res.status})`,
            summary: serverDetail || 'O servidor retornou um erro inesperado ao processar esta etapa.',
            causes: ['Falha interna momentânea na API ou na conexão com o banco do Horus.'],
            action: meta.isWriteHorus
              ? 'Consulte a aba "Histórico & Status Horus" antes de tentar novamente.'
              : 'Aguarde alguns segundos e tente novamente. Se o erro se repetir, envie o detalhe técnico abaixo ao suporte.',
            safetyNote,
            isWriteHorus: meta.isWriteHorus,
            technical: `HTTP ${res.status} — ${url}${serverDetail ? ` | ${serverDetail}` : ''}`,
          };
        }

        setStageError(errInfo);
        if (!meta.silentToast) toast.error(errInfo.title);
        return { ok: false, error: errInfo };
      } catch (err: any) {
        const isAbort = err?.name === 'AbortError';
        const errInfo: StageErrorInfo = isAbort
          ? {
              stage: meta.stage,
              severity: 'warning',
              title: 'Tempo limite de espera atingido pelo navegador',
              summary: `A etapa "${meta.stage}" excedeu ${Math.round(timeoutMs / 1000)} segundos sem resposta final do servidor.`,
              causes: [
                'O servidor do Horus está respondendo com lentidão momentânea.',
                'Volume muito alto de itens sendo validados ou gravados de uma só vez.',
              ],
              action: meta.isWriteHorus
                ? 'NÃO clique em enviar novamente ainda. Abra "Histórico & Status Horus" e clique em "Atualizar Status" para conferir o que foi gravado.'
                : 'Aguarde alguns segundos e tente novamente.',
              safetyNote,
              isWriteHorus: meta.isWriteHorus,
              technical: `AbortError (timeout ${Math.round(timeoutMs / 1000)}s) — ${url}`,
            }
          : {
              stage: meta.stage,
              severity: 'warning',
              title: 'Falha de comunicação ou tempo limite excedido (Erro de Rede)',
              summary: meta.isUpload
                ? 'O navegador não conseguiu concluir o envio/processamento da planilha junto ao servidor.'
                : 'Não foi possível concluir a comunicação com a API do PDV B2B/Horus.',
              causes: meta.isUpload
                ? [
                    'O cruzamento de muitos ISBNs no Horus ultrapassou o tempo limite do servidor (HTTP 504 sem cabeçalho CORS aparece no navegador como "Failed to fetch").',
                    'A planilha foi editada ou salva no Excel após ter sido selecionada — o navegador bloqueia o reenvio do arquivo alterado.',
                    'Oscilação momentânea da internet, firewall local ou reinício do servidor.',
                  ]
                : [
                    'Tempo limite do servidor/proxy (HTTP 504) durante consulta longa ao Horus.',
                    'Oscilação momentânea na conexão de internet ou VPN/firewall.',
                    'Reinício breve da API em produção.',
                  ],
              action: meta.isWriteHorus
                ? 'Antes de tentar novamente, abra a aba "Histórico & Status Horus" e clique em "Atualizar Status" para garantir que nenhum cupom seja duplicado.'
                : meta.isUpload
                ? 'Aguarde alguns segundos e clique em "Carregar e Validar no Horus" novamente. Se você salvou a planilha no Excel recentemente, clique para selecionar o arquivo novamente.'
                : 'Verifique sua conexão de internet, aguarde alguns segundos e tente novamente.',
              safetyNote,
              isWriteHorus: meta.isWriteHorus,
              technical: `${err?.name || 'NetworkError'}: ${err?.message || 'Failed to fetch'} — ${url}`,
            };

        setStageError(errInfo);
        if (!meta.silentToast) toast.error(errInfo.title);
        return { ok: false, error: errInfo };
      } finally {
        clearTimeout(timeoutId);
      }
    },
    []
  );

  const clearPosDraft = useCallback(() => {
    try {
      localStorage.removeItem(getPosClosingDraftKey());
    } catch {
      // silencioso
    }
    setPosDraftSavedAt(null);
    setPosDraftRestoredBanner(null);
  }, []);

  // ── Carrega contexto inicial ───────────────────────────────────────────────

  const loadContext = useCallback(async (silent = false) => {
    if (!silent) {
      setLoadingContext(true);
      setContextError(null);
    }
    try {
      const res = await fetch(`${API_URL}/horus-event-closing/context`, {
        headers: authHeaders(),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body?.detail || 'Erro ao carregar contexto do Horus Direct.');
      }
      const data = await res.json();
      setBranches(data.branches || []);
      setPdvs(data.pdvs || []);
      setPaymentMethods(data.payment_methods || []);
      setTemplates(data.templates || []);
      setPosSessions(data.pos_sessions || []);

      // Auto-mapeia formas canônicas (CREDITO, DEBITO, DINHEIRO, PIX)
      const methods: HorusPaymentMethod[] = data.payment_methods || [];
      const autoMap: Record<string, number> = {};
      for (const canon of ['CREDITO', 'DEBITO', 'DINHEIRO', 'PIX', 'LINK', 'VOUCHER']) {
        const hit =
          methods.find((m) => m.habilita_pdv && m.canonical === canon) ||
          methods.find((m) => m.canonical === canon);
        if (hit) autoMap[canon] = hit.cod_forma;
      }
      if (!autoMap.OUTROS && methods.length > 0) {
        autoMap.OUTROS = (methods.find((m) => m.habilita_pdv) || methods[0]).cod_forma;
      }
      // Sobrepõe com o De/Para salvo pela empresa no PostgreSQL (se houver)
      const savedMap: Record<string, number> = data.saved_payment_mapping || {};
      const effectiveAutoMap: Record<string, number> = { ...autoMap };
      for (const [k, v] of Object.entries(savedMap)) {
        if (methods.some((m) => m.cod_forma === Number(v))) {
          effectiveAutoMap[k.toUpperCase()] = Number(v);
        }
      }
      const savedCredit = data.saved_credit_rules || {};

      const firstReady = (data.pdvs || []).find((p: HorusPDVConfig) => p.ready) || (data.pdvs || [])[0];

      // Na carga inicial, tenta retomar automaticamente o fechamento em andamento do PDV B2B (se houver)
      if (!draftHydratedRef.current) {
        draftHydratedRef.current = true;
        let restored = false;
        try {
          const rawDraft = localStorage.getItem(getPosClosingDraftKey());
          if (rawDraft) {
            const d = JSON.parse(rawDraft);
            const sessionExists =
              d?.sourceType === 'CRONUZ_POS' &&
              d?.selectedSessionId &&
              (data.pos_sessions || []).some((s: POSSessionSummary) => String(s.id) === String(d.selectedSessionId));
            if (sessionExists) {
              setSourceType('CRONUZ_POS');
              setStep(([1, 2, 3, 4].includes(d.step) ? d.step : 1) as 1 | 2 | 3 | 4);
              if (typeof d.eventTitle === 'string') setEventTitle(d.eventTitle);
              if (typeof d.eventBaseDate === 'string') setEventBaseDate(d.eventBaseDate);
              setSelectedSessionId(String(d.selectedSessionId));
              setPosDateFrom(typeof d.posDateFrom === 'string' ? d.posDateFrom : '');
              setPosDateTo(typeof d.posDateTo === 'string' ? d.posDateTo : '');
              setIncludeAlreadySent(Boolean(d.includeAlreadySent));
              if (d.posClosingMode === 'INDIVIDUAL' || d.posClosingMode === 'AUTO_CAP') {
                setPosClosingMode(d.posClosingMode);
              }
              if (Array.isArray(d.items)) setItems(d.items);
              setItemsDirty(Boolean(d.itemsDirty));
              if (typeof d.effectiveFinancialTarget === 'number') setEffectiveFinancialTarget(d.effectiveFinancialTarget);
              if (d.adjustmentStrategy === 'SMART_RANDOM' || d.adjustmentStrategy === 'SMART_PROPORTIONAL') {
                setAdjustmentStrategy(d.adjustmentStrategy);
              }
              if (d.appliedAdjustmentMeta) setAppliedAdjustmentMeta(d.appliedAdjustmentMeta);
              if (Array.isArray(d.individualSales)) setIndividualSales(d.individualSales);
              if (Array.isArray(d.loadedPosSaleIds)) setLoadedPosSaleIds(d.loadedPosSaleIds);
              if (Array.isArray(d.posPaymentsOverview)) setPosPaymentsOverview(d.posPaymentsOverview);
              if (Array.isArray(d.posOriginalDetectedPayments)) setPosOriginalDetectedPayments(d.posOriginalDetectedPayments);

              const validPdv = (data.pdvs || []).find((p: HorusPDVConfig) => p.cod_pdve === d.selectedPdveCode);
              if (validPdv) {
                setSelectedPdveCode(validPdv.cod_pdve);
              } else if (firstReady) {
                setSelectedPdveCode(firstReady.cod_pdve);
              }
              if (d.selectedCustomer?.cod_cli) {
                setSelectedCustomer(d.selectedCustomer);
              } else if (firstReady) {
                setSelectedCustomer({
                  cod_cli: firstReady.default_cod_cli || 1,
                  nom_cli: firstReady.default_nom_cli || 'CONSUMIDORES DIVERSOS',
                });
              }

              if (typeof d.maxCouponAmount === 'number' && d.maxCouponAmount > 0) setMaxCouponAmount(d.maxCouponAmount);
              if (d.splitMode === 'AUTO_CAP' || d.splitMode === 'FIXED_COUNT' || d.splitMode === 'INDIVIDUAL') {
                setSplitMode(d.splitMode);
              }
              if (typeof d.requestedCouponCount === 'number') setRequestedCouponCount(d.requestedCouponCount);
              if (Array.isArray(d.paymentsSummary)) setPaymentsSummary(d.paymentsSummary);
              setPaymentMethodMap({ ...effectiveAutoMap, ...(d.paymentMethodMap || {}) });
              if (typeof d.creditFirstDueDays === 'number') setCreditFirstDueDays(d.creditFirstDueDays);
              if (typeof d.creditIntervalDays === 'number') setCreditIntervalDays(d.creditIntervalDays);

              if (Array.isArray(d.plannedCoupons)) setPlannedCoupons(d.plannedCoupons);
              if (typeof d.expandedCouponSeq === 'number' || d.expandedCouponSeq === null) {
                setExpandedCouponSeq(d.expandedCouponSeq);
              }
              if (Array.isArray(d.selectedCouponSeqs)) setSelectedCouponSeqs(d.selectedCouponSeqs);
              if (d.couponSendState && typeof d.couponSendState === 'object') setCouponSendState(d.couponSendState);
              if (typeof d.activeBatchId === 'number' || d.activeBatchId === null) setActiveBatchId(d.activeBatchId);
              setLastHorusSyncAt(null);

              const savedIso = typeof d.savedAt === 'string' ? d.savedAt : new Date().toISOString();
              setPosDraftSavedAt(savedIso);
              setPosDraftRestoredBanner({
                savedAt: savedIso,
                step: Number(d.step || 1),
                title: d.eventTitle || `Sessão #${d.selectedSessionId}`,
              });
              restored = true;
            } else {
              localStorage.removeItem(getPosClosingDraftKey());
            }
          }
        } catch {
          try {
            localStorage.removeItem(getPosClosingDraftKey());
          } catch {
            // silencioso
          }
        }

        if (!restored) {
          if (firstReady) {
            setSelectedPdveCode(firstReady.cod_pdve);
            setSelectedCustomer({
              cod_cli: firstReady.default_cod_cli || 1,
              nom_cli: firstReady.default_nom_cli || 'CONSUMIDORES DIVERSOS',
            });
          }
          setPaymentMethodMap(effectiveAutoMap);
          if (typeof savedCredit.credit_first_due_days === 'number') {
            setCreditFirstDueDays(savedCredit.credit_first_due_days);
          }
          if (typeof savedCredit.credit_interval_days === 'number') {
            setCreditIntervalDays(savedCredit.credit_interval_days);
          }
        }
      }
    } catch (e: any) {
      if (!silent) {
        setContextError(e?.message || 'Erro de conexão');
      }
    } finally {
      if (!silent) {
        setLoadingContext(false);
      }
    }
  }, [authHeaders]);

  const loadBatches = useCallback(async () => {
    setLoadingBatches(true);
    try {
      const result = await safeApiFetch<{ batches: any[] }>(
        `${API_URL}/horus-event-closing/batches`,
        { headers: authHeaders() },
        { stage: 'Histórico — Consulta ao Vivo no Horus', timeoutMs: 90000 }
      );
      if (result.ok) {
        setBatches(result.data.batches || []);
      }
    } finally {
      setLoadingBatches(false);
    }
  }, [authHeaders, safeApiFetch]);

  const handleRemoveBatchFromPdv = async (batch: any) => {
    if (!batch?.can_remove_batch) {
      toast.error('Este lote não pode ser removido porque já possui nota fiscal vinculada no Horus.');
      return;
    }
    const ok = window.confirm(
      `Remover o Lote #${batch.id} ("${batch.title}") do PDV do Horus?\n\n` +
        `• ${batch.removable_count} cupom(ns) pré-salvo(s) (sem número de nota) serão excluídos de NF_SERIE no Horus.\n` +
        `• Se o fechamento veio do PDV B2B, as vendas serão liberadas para novo fechamento.\n` +
        `• A trava de segurança revalida ao vivo no Horus antes de apagar.`
    );
    if (!ok) return;

    setRemovingBatchId(batch.id);
    try {
      const result = await safeApiFetch<any>(
        `${API_URL}/horus-event-closing/batches/${batch.id}/remove-from-pdv`,
        { method: 'POST', headers: authHeaders() },
        { stage: `Histórico — Remoção Segura do Lote #${batch.id}`, isWriteHorus: true, timeoutMs: 120000 }
      );
      if (!result.ok) {
        await loadBatches();
        return;
      }
      toast.success(
        `Lote #${batch.id} removido com segurança do PDV Horus (${result.data.removed_count || 0} cupom(ns) estornado(s)).`
      );
      await loadBatches();
      loadContext(true);
    } finally {
      setRemovingBatchId(null);
    }
  };

  const handleRemoveCouponFromPdv = async (batch: any, cp: any) => {
    if (!cp?.can_remove) {
      toast.error(cp?.remove_block_reason || 'Este cupom já possui nota fiscal vinculada e não pode ser removido.');
      return;
    }
    const ok = window.confirm(
      `Remover o Cupom #${cp.coupon_seq} (COD_SERIE ${cp.horus_cod_serie || '—'} • ${fmtBRL(cp.total_net)}) do PDV do Horus?\n\n` +
        `A remoção só é concluída se o cupom continuar sem número de nota fiscal no Horus.`
    );
    if (!ok) return;

    setRemovingCouponId(cp.id);
    try {
      const result = await safeApiFetch<any>(
        `${API_URL}/horus-event-closing/coupons/${cp.id}/remove-from-pdv`,
        { method: 'POST', headers: authHeaders() },
        { stage: `Histórico — Remoção Segura do Cupom #${cp.coupon_seq}`, isWriteHorus: true, timeoutMs: 120000 }
      );
      if (!result.ok) {
        await loadBatches();
        return;
      }
      toast.success(
        `Cupom #${cp.coupon_seq} (COD_SERIE ${cp.horus_cod_serie || '—'}) removido com segurança do PDV Horus.`
      );
      await loadBatches();
      loadContext(true);
    } finally {
      setRemovingCouponId(null);
    }
  };

  useEffect(() => {
    loadContext();
  }, [loadContext]);

  useEffect(() => {
    if (mainTab === 'history') {
      loadBatches();
    }
  }, [mainTab, loadBatches]);

  // Busca de clientes Horus com debounce
  useEffect(() => {
    if (!showCustomerDropdown) return;
    const t = setTimeout(async () => {
      setSearchingCustomers(true);
      try {
        const res = await fetch(
          `${API_URL}/horus-event-closing/customers/search?q=${encodeURIComponent(customerSearch)}`,
          { headers: authHeaders() }
        );
        if (res.ok) {
          const data = await res.json();
          setCustomerResults(data.customers || []);
        }
      } finally {
        setSearchingCustomers(false);
      }
    }, 280);
    return () => clearTimeout(t);
  }, [customerSearch, showCustomerDropdown, authHeaders]);

  // Carrega status de fechamento por período/dia da sessão PDV Cronuz selecionada
  useEffect(() => {
    if (sourceType !== 'CRONUZ_POS' || !selectedSessionId) {
      setPosPeriodStatus(null);
      return;
    }
    let cancelled = false;
    const fetchPeriod = async () => {
      setLoadingPosPeriod(true);
      try {
        const qs = new URLSearchParams();
        if (posDateFrom) qs.set('date_from', posDateFrom);
        if (posDateTo) qs.set('date_to', posDateTo);
        const res = await fetch(
          `${API_URL}/horus-event-closing/pos-sessions/${selectedSessionId}/period-status?${qs.toString()}`,
          { headers: authHeaders() }
        );
        if (res.ok && !cancelled) {
          const data = await res.json();
          setPosPeriodStatus(data);
        }
      } catch {
        // silencioso
      } finally {
        if (!cancelled) setLoadingPosPeriod(false);
      }
    };
    fetchPeriod();
    return () => {
      cancelled = true;
    };
  }, [sourceType, selectedSessionId, posDateFrom, posDateTo, authHeaders]);

  // ── Helper: Converte pagamentos detectados em lista editável ───────────────

  const applyDetectedPayments = useCallback(
    (
      detected: { label: string; canonical: string; amount: number; installments?: number; sale_date?: string }[],
      baseDateStr: string
    ) => {
      if (!detected || detected.length === 0) return;
      const entries: PaymentSummaryEntry[] = detected
        .filter((d) => d.amount > 0)
        .map((d, i) => {
          const codForma =
            paymentMethodMap[d.canonical] ||
            pdvPaymentMethods.find((m) => m.canonical === d.canonical)?.cod_forma ||
            pdvPaymentMethods[0]?.cod_forma ||
            2;
          const mObj = paymentMethods.find((m) => m.cod_forma === codForma);
          const isCredit = d.canonical === 'CREDITO';
          const inst = isCredit ? Math.max(1, Number(d.installments || 1)) : 1;
          return {
            id: `pay-${Date.now()}-${i}`,
            cod_forma: codForma,
            nom_forma: mObj?.nom_forma || d.label,
            amount: Number(d.amount.toFixed(2)),
            installments: inst,
            first_due_days: isCredit ? 30 : 0,
            interval_days: 30,
            base_date: d.sale_date || baseDateStr,
          };
        });
      setPaymentsSummary(entries);
    },
    [paymentMethodMap, pdvPaymentMethods, paymentMethods]
  );

  // ── Etapa 1: Upload & Inspeção de Planilha ─────────────────────────────────

  const handleFileSelected = async (file: File | null, customSheet?: string, customHeaderRow?: number) => {
    if (!file) return;
    setStageError(null);
    if (file.size > MAX_FILE_SIZE_BYTES) {
      setStageError({
        stage: 'Etapa 1 — Leitura da Planilha',
        severity: 'error',
        title: 'Planilha acima do limite máximo permitido (10 MB)',
        summary: `O arquivo "${file.name}" possui ${(file.size / (1024 * 1024)).toFixed(2)} MB e ultrapassa o limite seguro de 10 MB.`,
        causes: ['Planilha com abas extras, imagens embutidas ou excesso de formatação.'],
        action: 'Remova abas/imagens desnecessárias ou salve como .CSV e selecione novamente.',
        safetyNote: 'Operação 100% segura: nenhum dado foi enviado ou gravado no Horus.',
      });
      toast.error('O arquivo excede o limite máximo permitido de 10 MB para planilhas de eventos.');
      return;
    }
    setUploadedFile(file);
    if (!eventTitle.trim()) {
      setEventTitle(file.name.replace(/\.[^.]+$/, ''));
    }

    // Cria snapshot imutável em memória para impedir erro ERR_UPLOAD_FILE_CHANGED se o usuário salvar no Excel
    let blobToSend: Blob = file;
    try {
      if (!customSheet && !customHeaderRow) {
        const buf = await file.arrayBuffer();
        blobToSend = new Blob([buf], { type: file.type || 'application/octet-stream' });
        uploadedFileSnapshotRef.current = { blob: blobToSend, name: file.name };
      } else if (uploadedFileSnapshotRef.current) {
        blobToSend = uploadedFileSnapshotRef.current.blob;
      } else {
        const buf = await file.arrayBuffer();
        blobToSend = new Blob([buf], { type: file.type || 'application/octet-stream' });
        uploadedFileSnapshotRef.current = { blob: blobToSend, name: file.name };
      }
    } catch {
      blobToSend = file;
    }

    await runWithProgress(
      [
        { pct: 25, label: 'Etapa 1/2: Lendo estrutura e abas da planilha...' },
        { pct: 75, label: 'Etapa 2/2: Identificando colunas de ISBN, quantidade, valores e pagamentos...' },
      ],
      async () => {
        const fd = new FormData();
        fd.append('file', blobToSend, file.name);
        if (customSheet) fd.append('sheet_name', customSheet);
        fd.append('header_row', String(customHeaderRow || headerRow || 1));

        const result = await safeApiFetch<any>(
          `${API_URL}/horus-event-closing/spreadsheet/inspect`,
          { method: 'POST', headers: authHeaders(), body: fd },
          { stage: 'Etapa 1 — Inspeção da Planilha', isUpload: true, isWriteHorus: false, timeoutMs: 90000 }
        );
        if (!result.ok) return;
        const data = result.data;
        setInspectData(data);
        setSheetName(data.active_sheet || '');
        if (!customSheet && data.detected_payment_sheet) {
          setPaymentSheetName(data.detected_payment_sheet);
        }
        // Só sobrescreve o mapeamento se nenhum template salvo estiver selecionado
        if (!selectedTemplateId) {
          setColMapping({
            net_value_type: 'TOTAL',
            gross_value_type: 'TOTAL',
            ...(data.suggested_mapping || {}),
          });
        }
        if (data.detected_payments?.length) {
          applyDetectedPayments(data.detected_payments, eventBaseDate);
        }
        toast.success(`Planilha carregada: ${data.total_rows} linha(s) na aba "${data.active_sheet}".`);
      }
    );
  };

  const handleApplyTemplate = (tplIdStr: string) => {
    setSelectedTemplateId(tplIdStr);
    if (!tplIdStr) {
      if (inspectData?.suggested_mapping) {
        setColMapping({
          net_value_type: 'TOTAL',
          gross_value_type: 'TOTAL',
          ...inspectData.suggested_mapping,
        });
      }
      return;
    }
    const tpl = templates.find((t) => String(t.id) === tplIdStr);
    if (!tpl) return;
    if (tpl.mode === 'INDIVIDUAL_COUPONS') {
      setSourceType('SPREADSHEET_INDIVIDUAL');
    } else {
      setSourceType('SPREADSHEET_CONSOLIDATED');
    }
    if (tpl.sheet_name) setSheetName(tpl.sheet_name);
    if (tpl.payment_sheet_name !== undefined && tpl.payment_sheet_name !== null) {
      setPaymentSheetName(tpl.payment_sheet_name);
    }
    if (tpl.header_row) setHeaderRow(tpl.header_row);
    if (tpl.column_mapping) {
      setColMapping({
        net_value_type: 'TOTAL',
        gross_value_type: 'TOTAL',
        ...tpl.column_mapping,
      });
    }
    if (tpl.payment_mapping && Object.keys(tpl.payment_mapping).length > 0) {
      setPaymentMethodMap((prev) => ({ ...prev, ...tpl.payment_mapping }));
    }
    if (tpl.default_pdve_code && pdvs.some((p) => p.cod_pdve === tpl.default_pdve_code)) {
      setSelectedPdveCode(tpl.default_pdve_code);
    }
    toast.success(`Modelo "${tpl.name}" aplicado!`);
  };

  const handleSaveTemplate = async (overwriteSelectedId?: number | null) => {
    const trimmedName = newTemplateName.trim();
    if (!trimmedName) {
      toast.error('Informe um nome para salvar o modelo.');
      return;
    }
    setSavingTemplate(true);
    try {
      const isUpdate = Boolean(overwriteSelectedId);
      const url = isUpdate
        ? `${API_URL}/horus-event-closing/templates/${overwriteSelectedId}`
        : `${API_URL}/horus-event-closing/templates`;
      const result = await safeApiFetch<EventTemplate>(
        url,
        {
          method: isUpdate ? 'PUT' : 'POST',
          headers: { ...authHeaders(), 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: trimmedName,
            mode: sourceType === 'SPREADSHEET_INDIVIDUAL' ? 'INDIVIDUAL_COUPONS' : 'CONSOLIDATED',
            sheet_name: sheetName || null,
            payment_sheet_name: paymentSheetName || null,
            header_row: headerRow,
            column_mapping: colMapping,
            payment_mapping: paymentMethodMap,
            default_pdve_code: selectedPdveCode,
            default_customer_code: selectedCustomer?.cod_cli || null,
          }),
        },
        { stage: 'Etapa 1 — Salvar Modelo de Planilha', isWriteHorus: false, timeoutMs: 30000 }
      );
      if (!result.ok) return;
      const savedTpl = result.data;
      setTemplates((prev) => [savedTpl, ...prev.filter((t) => t.id !== savedTpl.id)]);
      setSelectedTemplateId(String(savedTpl.id));
      setNewTemplateName('');
      setShowSaveTemplateBox(false);
      toast.success(
        isUpdate
          ? `Modelo "${savedTpl.name}" atualizado com sucesso!`
          : `Modelo "${savedTpl.name}" salvo para futuros fechamentos!`
      );
    } finally {
      setSavingTemplate(false);
    }
  };

  const handleDeleteTemplate = async (tplId: number) => {
    const tpl = templates.find((t) => t.id === tplId);
    if (!tpl) return;
    if (!window.confirm(`Excluir o modelo salvo "${tpl.name}"?`)) return;
    const result = await safeApiFetch<any>(
      `${API_URL}/horus-event-closing/templates/${tplId}`,
      { method: 'DELETE', headers: authHeaders() },
      { stage: 'Etapa 1 — Excluir Modelo de Planilha', isWriteHorus: false, timeoutMs: 30000 }
    );
    if (!result.ok) return;
    setTemplates((prev) => prev.filter((t) => t.id !== tplId));
    if (selectedTemplateId === String(tplId)) {
      setSelectedTemplateId('');
    }
    toast.success(`Modelo "${tpl.name}" removido.`);
  };

  // ── Etapa 1 -> Etapa 2: Processar Origem e Cruzar no Horus ─────────────────

  const handleLoadAndValidateSource = async () => {
    if (sourceType === 'CRONUZ_POS') {
      if (!selectedSessionId) {
        toast.error('Selecione uma sessão do PDV B2B.');
        return;
      }
      await runWithProgress(
        [
          { pct: 20, label: 'Etapa 1/3: Carregando vendas da sessão no PDV B2B...' },
          { pct: 55, label: 'Etapa 2/3: Cruzando ISBNs e preços de capa no Horus...' },
          { pct: 85, label: 'Etapa 3/3: Conferindo saldo do local e divergências...' },
        ],
        async () => {
          const qs = new URLSearchParams();
          if (posDateFrom) qs.set('date_from', posDateFrom);
          if (posDateTo) qs.set('date_to', posDateTo);
          if (includeAlreadySent) qs.set('include_already_sent', 'true');
          if (selectedPdv) {
            qs.set('cod_empresa', String(selectedPdv.cod_empresa));
            qs.set('cod_filial', String(selectedPdv.cod_filial));
            if (selectedPdv.cod_local) qs.set('cod_local', String(selectedPdv.cod_local));
            if (selectedPdv.valida_saldo) qs.set('valida_saldo', 'true');
          }
          const result = await safeApiFetch<any>(
            `${API_URL}/horus-event-closing/pos-sessions/${selectedSessionId}/sales?${qs.toString()}`,
            { headers: authHeaders() },
            { stage: 'Etapa 1 — Carregamento do PDV B2B e Cruzamento no Horus', isWriteHorus: false, timeoutMs: 120000 }
          );
          if (!result.ok) return;
          const data = result.data;
          if (!eventTitle.trim() && data.session?.title) {
            setEventTitle(`PDV B2B — ${data.session.title}`);
          }
          setItems(data.items || []);
          setPreAdjustmentItems(null);
          setAppliedAdjustmentMeta(null);
          setIndividualSales(data.sales || []);
          setLoadedPosSaleIds(data.loaded_pos_sale_ids || []);
          setPosPaymentsOverview(data.payments_overview || []);
          setPosOriginalDetectedPayments(data.detected_payments || []);
          setShowCronuzFinancialAdjust(false);
          setShowCronuzMethodMapOverride(false);
          setSplitMode(posClosingMode);
          const detectedPaySum = (data.detected_payments || []).reduce((acc: number, d: any) => acc + Number(d.amount || 0), 0);
          setEffectiveFinancialTarget(
            Number((detectedPaySum > 0 ? detectedPaySum : Number(data.summary?.total_net || 0)).toFixed(2))
          );
          if (data.detected_payments?.length) {
            applyDetectedPayments(data.detected_payments, eventBaseDate);
          }
          setItemsDirty(false);
          if (!data.items || data.items.length === 0) {
            toast.warning(
              data.skipped_already_sent_count > 0
                ? `Todas as ${data.skipped_already_sent_count} venda(s) deste período já foram fechadas no Horus. Marque "Incluir vendas já enviadas" se quiser reprocessar.`
                : 'Nenhuma venda encontrada nesta sessão para o período selecionado.'
            );
            return;
          }
          setStep(2);
          if (data.skipped_already_sent_count > 0) {
            toast.info(`${data.skipped_already_sent_count} venda(s) já enviada(s) anteriormente foram ocultadas por segurança.`);
          }
          toast.success(`${data.items?.length || 0} item(ns) de ${data.sales?.length || 0} venda(s) validado(s) no Horus!`);
        }
      );
      return;
    }

    // Planilha Consolidada ou Individual
    if (!uploadedFile) {
      toast.error('Envie a planilha (.xlsx ou .csv) antes de continuar.');
      return;
    }
    if (!colMapping.isbn || !colMapping.quantity || !colMapping.net_value) {
      toast.error('Mapeie obrigatoriamente ISBN/EAN, Quantidade e Valor Vendido.');
      return;
    }
    if (sourceType === 'SPREADSHEET_INDIVIDUAL' && !colMapping.coupon_ref) {
      toast.error('No modo Cupons Individuais, mapeie a coluna de Nº/ID do Cupom.');
      return;
    }

    await runWithProgress(
      [
        { pct: 20, label: 'Etapa 1/3: Lendo linhas e normalizando valores da planilha...' },
        { pct: 60, label: 'Etapa 2/3: Cruzando ISBNs em lote no Horus (ITENS_ESTOQUE_GERAL)...' },
        { pct: 88, label: 'Etapa 3/3: Apontando divergências de ISBN, preço e saldo...' },
      ],
      async () => {
        const fd = new FormData();
        const snap = uploadedFileSnapshotRef.current;
        if (snap) {
          fd.append('file', snap.blob, snap.name);
        } else {
          fd.append('file', uploadedFile);
        }
        fd.append('mode', sourceType === 'SPREADSHEET_INDIVIDUAL' ? 'INDIVIDUAL_COUPONS' : 'CONSOLIDATED');
        if (sheetName) fd.append('sheet_name', sheetName);
        if (paymentSheetName) fd.append('payment_sheet_name', paymentSheetName);
        fd.append('header_row', String(headerRow || 1));
        fd.append('column_mapping_json', JSON.stringify(colMapping));
        if (selectedPdv) {
          fd.append('cod_empresa', String(selectedPdv.cod_empresa));
          fd.append('cod_filial', String(selectedPdv.cod_filial));
          if (selectedPdv.cod_local) fd.append('cod_local', String(selectedPdv.cod_local));
          fd.append('valida_saldo', String(selectedPdv.valida_saldo));
        }

        const result = await safeApiFetch<any>(
          `${API_URL}/horus-event-closing/spreadsheet/parse`,
          { method: 'POST', headers: authHeaders(), body: fd },
          { stage: 'Etapa 1 — Processamento da Planilha e Cruzamento de ISBNs no Horus', isUpload: true, isWriteHorus: false, timeoutMs: 150000 }
        );
        if (!result.ok) return;
        const data = result.data;
        setItems(data.items || []);
        setPreAdjustmentItems(null);
        setAppliedAdjustmentMeta(null);
        setIndividualSales(data.individual_sales || []);
        setPosPaymentsOverview([]);
        setPosOriginalDetectedPayments([]);
        setShowCronuzFinancialAdjust(false);
        setShowCronuzMethodMapOverride(false);
        setSplitMode(sourceType === 'SPREADSHEET_INDIVIDUAL' ? 'INDIVIDUAL' : 'AUTO_CAP');
        const detectedPaySum = (data.detected_payments || []).reduce((acc: number, d: any) => acc + Number(d.amount || 0), 0);
        setEffectiveFinancialTarget(
          Number((detectedPaySum > 0 ? detectedPaySum : Number(data.summary?.total_net || 0)).toFixed(2))
        );
        if (data.detected_payments?.length) {
          applyDetectedPayments(data.detected_payments, eventBaseDate);
        }
        setItemsDirty(false);
        setStep(2);
        if (data.summary?.skipped_zero_rows > 0) {
          toast.info(
            `${data.summary.skipped_zero_rows} linha(s) sem venda (Qtd 0 / R$ 0,00) ignoradas automaticamente.`
          );
        }
        toast.success(`Levantamento validado: ${data.summary?.valid_rows || 0} OK, ${data.summary?.errors_count || 0} divergência(s).`);
      }
    );
  };

  // ── Etapa 2: Edição Inline e Revalidação no Horus ──────────────────────────

  const handleRevalidateItems = async (overridePdv?: HorusPDVConfig | null, overrideItems?: ValidatedItem[]) => {
    const targetItems = overrideItems || items;
    const pdv = overridePdv !== undefined ? overridePdv : selectedPdv;
    if (targetItems.length === 0) return;

    await runWithProgress(
      [
        { pct: 35, label: 'Etapa 1/2: Reconsultando ISBNs e preços de capa no Horus...' },
        { pct: 80, label: 'Etapa 2/2: Atualizando saldos do local e recalculando divergências...' },
      ],
      async () => {
        const result = await safeApiFetch<any>(
          `${API_URL}/horus-event-closing/validate-items`,
          {
            method: 'POST',
            headers: { ...authHeaders(), 'Content-Type': 'application/json' },
            body: JSON.stringify({
              cod_empresa: pdv?.cod_empresa || null,
              cod_filial: pdv?.cod_filial || null,
              cod_local: pdv?.cod_local || null,
              valida_saldo: pdv?.valida_saldo || false,
              items: targetItems,
            }),
          },
          { stage: 'Etapa 2 — Revalidação de ISBNs e Saldos no Horus', isWriteHorus: false, timeoutMs: 120000 }
        );
        if (!result.ok) return;
        const data = result.data;
        setItems(data.items || []);
        setItemsDirty(false);
        toast.success(`Revalidação concluída: ${data.summary?.errors_count || 0} erro(s), ${data.summary?.warnings_count || 0} alerta(s).`);
      }
    );
  };

  const updateItemField = (rowId: string, field: 'isbn' | 'quantity' | 'net_total', val: any) => {
    setItems((prev) =>
      prev.map((it) => {
        if (it.row_id !== rowId) return it;
        const next = { ...it, [field]: val };
        if (field === 'quantity' || field === 'net_total') {
          const q = Number(next.quantity || 0);
          const nt = Number(next.net_total || 0);
          next.unit_net = q > 0 ? Number((nt / q).toFixed(4)) : 0;
        }
        return next;
      })
    );
    setItemsDirty(true);
  };

  const removeItemRow = (rowId: string) => {
    setItems((prev) => prev.filter((it) => it.row_id !== rowId));
  };

  const removeAllErrorRows = () => {
    const count = items.filter((i) => i.status === 'ERROR').length;
    if (count === 0) return;
    setItems((prev) => prev.filter((i) => i.status !== 'ERROR'));
    toast.success(`${count} linha(s) com erro bloqueante removida(s).`);
  };

  const handleApplyFinancialTarget = async () => {
    if (effectiveFinancialTarget <= 0) {
      toast.error('Informe o valor financeiro efetivado (maior que R$ 0,00).');
      return;
    }
    // Sempre aplica sobre a base original (antes do ajuste anterior) se já houver snapshot,
    // evitando acumular distorções se o usuário testar ou alterar o valor alvo.
    const baseItems = preAdjustmentItems
      ? items.map((cur) => {
          const orig = preAdjustmentItems.find((p) => p.row_id === cur.row_id);
          return orig
            ? {
                ...cur,
                net_total: orig.net_total,
                unit_net: orig.unit_net,
                gross_unit: orig.gross_unit,
                gross_total: orig.gross_total,
                discount_total: orig.discount_total,
                financial_adjustment_delta: 0,
              }
            : cur;
        })
      : items;

    setApplyingTarget(true);
    try {
      const result = await safeApiFetch<any>(
        `${API_URL}/horus-event-closing/reconcile-financial-target`,
        {
          method: 'POST',
          headers: { ...authHeaders(), 'Content-Type': 'application/json' },
          body: JSON.stringify({
            target_financial_amount: effectiveFinancialTarget,
            strategy: adjustmentStrategy,
            items: baseItems,
          }),
        },
        { stage: 'Etapa 2 — Ajuste Inteligente pelo Financeiro Efetivado', isWriteHorus: false, timeoutMs: 60000 }
      );
      if (!result.ok) return;
      const data = result.data;
      if (!preAdjustmentItems) {
        setPreAdjustmentItems(baseItems);
      }
      setItems(data.items || []);
      setAppliedAdjustmentMeta(data.adjustment || null);
      setItemsDirty(false);

      // Se havia apenas 1 forma de pagamento genérica no resumo e ela estava igual ao total anterior, atualiza
      if (paymentsSummary.length === 1 && data.adjustment?.original_total) {
        if (Math.abs(paymentsSummary[0].amount - Number(data.adjustment.original_total)) <= 0.05) {
          setPaymentsSummary((prev) =>
            prev.map((p, i) => (i === 0 ? { ...p, amount: Number(effectiveFinancialTarget.toFixed(2)) } : p))
          );
        }
      }

      const adj = data.adjustment;
      if (adj) {
        const sign = adj.delta >= 0 ? '+' : '';
        toast.success(
          `Ajuste inteligente aplicado em ${adj.adjusted_items_count} item(ns) (${sign}${fmtBRL(adj.delta)}) → Total fechado em ${fmtBRL(adj.final_total)}!`
        );
        if (adj.exceeded_cover_price) {
          toast.warning('O acréscimo superou a folga total até o preço de capa; o excedente foi diluído nos itens de maior giro.');
        }
      }
    } catch (e: any) {
      toast.error(e?.message || 'Erro ao aplicar ajuste financeiro.');
    } finally {
      setApplyingTarget(false);
    }
  };

  const handleUndoFinancialTarget = () => {
    if (!preAdjustmentItems) return;
    setItems(
      items.map((cur) => {
        const orig = preAdjustmentItems.find((p) => p.row_id === cur.row_id);
        return orig ? { ...orig, financial_adjustment_delta: 0 } : { ...cur, financial_adjustment_delta: 0 };
      })
    );
    setPreAdjustmentItems(null);
    setAppliedAdjustmentMeta(null);
    toast.info('Ajuste financeiro desfeito — valores originais dos itens restaurados.');
  };

  const itemStats = useMemo(() => {
    let errors = 0;
    let warnings = 0;
    let ok = 0;
    let totalQty = 0;
    let totalGross = 0;
    let totalNet = 0;
    let totalCoverHeadroom = 0;
    for (const it of items) {
      if (it.status === 'ERROR') errors += 1;
      else if (it.status === 'WARNING') warnings += 1;
      else ok += 1;
      if (it.status !== 'ERROR') {
        totalQty += Number(it.quantity || 0);
        totalGross += Number(it.gross_total || 0);
        totalNet += Number(it.net_total || 0);
        const capaUnit = Math.max(Number(it.horus_cover_price || 0), Number(it.gross_unit || 0));
        const capaTotal = capaUnit * Number(it.quantity || 0);
        totalCoverHeadroom += Math.max(0, capaTotal - Number(it.net_total || 0));
      }
    }
    return {
      totalRows: items.length,
      errors,
      warnings,
      ok,
      totalQty,
      totalGross: Number(totalGross.toFixed(2)),
      totalNet: Number(totalNet.toFixed(2)),
      totalCoverHeadroom: Number(totalCoverHeadroom.toFixed(2)),
    };
  }, [items]);

  const filteredItems = useMemo(() => {
    const q = itemSearch.trim().toLowerCase();
    return items.filter((it) => {
      if (itemFilter !== 'ALL' && it.status !== itemFilter) return false;
      if (q) {
        return (
          it.isbn.toLowerCase().includes(q) ||
          (it.description || '').toLowerCase().includes(q) ||
          (it.coupon_ref || '').toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [items, itemFilter, itemSearch]);

  // ── Etapa 3: PDV, Cliente, Rateio Financeiro ───────────────────────────────

  const handleSelectPdv = (pdveCode: number) => {
    setSelectedPdveCode(pdveCode);
    const pdv = pdvs.find((p) => p.cod_pdve === pdveCode);
    if (pdv) {
      setSelectedCustomer({
        cod_cli: pdv.default_cod_cli || 1,
        nom_cli: pdv.default_nom_cli || 'CONSUMIDORES DIVERSOS',
      });
      if (items.length > 0) {
        handleRevalidateItems(pdv);
      }
    }
  };

  const handleQuickCreateCustomer = async () => {
    if (quickCliName.trim().length < 3) {
      toast.error('Informe o nome do cliente (mín. 3 caracteres).');
      return;
    }
    setCreatingQuickCli(true);
    try {
      const res = await fetch(`${API_URL}/horus-event-closing/customers/quick-create`, {
        method: 'POST',
        headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({
          nom_cli: quickCliName.trim(),
          cpf: quickCliCpf.trim() || null,
          email: quickCliEmail.trim() || null,
        }),
      });
      if (!res.ok) {
        const b = await res.json().catch(() => ({}));
        throw new Error(b?.detail || 'Erro ao cadastrar cliente.');
      }
      const created: HorusCustomer = await res.json();
      setSelectedCustomer(created);
      setShowQuickCustomerModal(false);
      setQuickCliName('');
      setQuickCliCpf('');
      setQuickCliEmail('');
      toast.success(`Cliente ${created.cod_cli} - ${created.nom_cli} criado no Horus!`);
    } catch (e: any) {
      toast.error(e?.message || 'Erro ao criar cliente');
    } finally {
      setCreatingQuickCli(false);
    }
  };

  const paymentsSummaryTotal = useMemo(
    () => Number(paymentsSummary.reduce((acc, p) => acc + Number(p.amount || 0), 0).toFixed(2)),
    [paymentsSummary]
  );

  const financialDiff = useMemo(
    () => Number((itemStats.totalNet - paymentsSummaryTotal).toFixed(2)),
    [itemStats.totalNet, paymentsSummaryTotal]
  );

  const addPaymentSummaryRow = () => {
    const defM = pdvPaymentMethods[0];
    const remaining = Math.max(0, Number((itemStats.totalNet - paymentsSummaryTotal).toFixed(2)));
    setPaymentsSummary((prev) => [
      ...prev,
      {
        id: `pay-${Date.now()}`,
        cod_forma: defM?.cod_forma || 2,
        nom_forma: defM?.nom_forma || 'C CREDITO',
        amount: remaining,
        installments: 1,
        first_due_days: defM?.canonical === 'CREDITO' ? 30 : 0,
        interval_days: 30,
        base_date: eventBaseDate,
      },
    ]);
  };

  const handlePlanCoupons = async () => {
    if (!selectedPdv || !selectedPdv.ready) {
      toast.error('Selecione uma parametrização de PDV válida no Horus.');
      return;
    }
    if (!selectedCustomer) {
      toast.error('Selecione o cliente do Horus para vincular às vendas.');
      return;
    }
    if (itemStats.errors > 0) {
      toast.error(`Corrija ou remova as ${itemStats.errors} divergência(s) bloqueante(s) na Etapa 2 antes de planejar.`);
      return;
    }
    if (splitMode !== 'INDIVIDUAL') {
      if (paymentsSummary.length === 0) {
        toast.error('Informe ao menos uma forma de pagamento para o fechamento.');
        return;
      }
      if (Math.abs(financialDiff) > 0.01) {
        toast.error(`O total das formas de pagamento (${fmtBRL(paymentsSummaryTotal)}) precisa bater com o total dos itens (${fmtBRL(itemStats.totalNet)}).`);
        return;
      }
    }

    await runWithProgress(
      [
        { pct: 35, label: 'Etapa 1/2: Calculando divisão de cupons respeitando teto máximo...' },
        { pct: 80, label: 'Etapa 2/2: Rateando formas de pagamento e vencimentos pela data da venda...' },
      ],
      async () => {
        const payNames: Record<number, string> = {};
        paymentMethods.forEach((m) => {
          payNames[m.cod_forma] = m.nom_forma;
        });
        const result = await safeApiFetch<any>(
          `${API_URL}/horus-event-closing/plan-coupons`,
          {
            method: 'POST',
            headers: { ...authHeaders(), 'Content-Type': 'application/json' },
            body: JSON.stringify({
              source_type: sourceType,
              split_mode: splitMode,
              max_coupon_amount: maxCouponAmount,
              requested_coupon_count: splitMode === 'FIXED_COUNT' ? requestedCouponCount : null,
              event_base_date: eventBaseDate,
              items,
              payments_summary: paymentsSummary,
              individual_sales: individualSales,
              payment_method_map: paymentMethodMap,
              payment_method_names: payNames,
              credit_first_due_days: creditFirstDueDays,
              credit_interval_days: creditIntervalDays,
            }),
          },
          { stage: 'Etapa 3 — Cálculo de Divisão de Cupons e Rateio Financeiro', isWriteHorus: false, timeoutMs: 90000 }
        );
        if (!result.ok) return;
        const data = result.data;
        const list: PlannedCoupon[] = data.coupons || [];
        setPlannedCoupons(list);
        setSelectedCouponSeqs(list.map((c) => c.coupon_seq));
        setCouponSendState({});
        setActiveBatchId(null);
        setLastHorusSyncAt(null);
        setExpandedCouponSeq(list[0]?.coupon_seq || 1);
        setCommitResult(null);
        setStep(4);
        // Sincroniza imediatamente com PostgreSQL + Horus (NF_SERIE) para travar qualquer cupom já enviado
        await syncPlannedCouponsWithHorus(list, selectedPdv, true);
        toast.success(`${data.coupons_count} cupom(ns) planejado(s) com batimento exato!`);
      }
    );
  };

  // ── Etapa 4: Sincronização AO VIVO com Horus (Anti-Duplicidade) + De/Para ──

  const syncPlannedCouponsWithHorus = useCallback(
    async (
      couponsOverride?: PlannedCoupon[],
      pdvOverride?: HorusPDVConfig | null,
      silent = false
    ) => {
      const list = couponsOverride ?? plannedCoupons;
      const pdv = pdvOverride !== undefined ? pdvOverride : selectedPdv;
      if (!list || list.length === 0) return;

      setSyncingCouponsStatus(true);
      try {
        const res = await safeApiFetch<any>(
          `${API_URL}/horus-event-closing/sync-coupons-status`,
          {
            method: 'POST',
            headers: { ...authHeaders(), 'Content-Type': 'application/json' },
            body: JSON.stringify({
              cod_empresa: pdv?.cod_empresa || null,
              cod_filial: pdv?.cod_filial || null,
              pos_session_id: sourceType === 'CRONUZ_POS' && selectedSessionId ? Number(selectedSessionId) : null,
              coupons: list.map((c) => ({
                coupon_seq: c.coupon_seq,
                source_pos_sale_id: c.source_pos_sale_id ?? null,
                source_coupon_ref: c.source_coupon_ref ?? null,
              })),
            }),
          },
          {
            stage: 'Etapa 4 — Sincronização de Cupons Já Enviados no Horus',
            isWriteHorus: false,
            timeoutMs: 60000,
            silentToast: silent,
          }
        );
        if (!res.ok) return;
        const payload = res.data;
        const map: Record<string, any> = payload.coupons_status || {};
        const lockedSeqs = Object.keys(map).map((k) => Number(k));

        if (lockedSeqs.length > 0) {
          setCouponSendState((prev) => {
            const next = { ...prev };
            for (const [seqStr, info] of Object.entries(map)) {
              const seqNum = Number(seqStr);
              next[seqNum] = {
                status: 'SENT',
                horus_cod_serie: info.horus_cod_serie ?? prev[seqNum]?.horus_cod_serie ?? null,
                horus_nf_serie_label: info.horus_nf_serie_label ?? prev[seqNum]?.horus_nf_serie_label ?? null,
                nro_coo: info.nro_coo ?? null,
                tpo_serie: info.tpo_serie ?? null,
                source: info.source || 'HORUS_LIVE',
              };
            }
            return next;
          });
          setSelectedCouponSeqs((prev) => prev.filter((s) => !lockedSeqs.includes(s)));
        }
        if (payload.active_batch_id) {
          setActiveBatchId((prev) => prev ?? Number(payload.active_batch_id));
        }
        setLastHorusSyncAt(payload.synced_at || new Date().toISOString());

        if (!silent) {
          if (lockedSeqs.length > 0) {
            toast.success(
              `Sincronizado com Horus: ${lockedSeqs.length} cupom(ns) já possuem registro no Horus e foram travados contra reenvio.`
            );
          } else {
            toast.success('Sincronizado com Horus: nenhum dos cupons pendentes consta ainda no Horus.');
          }
        } else if (lockedSeqs.length > 0) {
          toast.info(
            `Trava automática ativa: ${lockedSeqs.length} cupom(ns) já constam no Horus e foram bloqueados contra duplicidade.`
          );
        }
      } finally {
        setSyncingCouponsStatus(false);
      }
    },
    [plannedCoupons, selectedPdv, sourceType, selectedSessionId, authHeaders, safeApiFetch]
  );

  // Sincroniza automaticamente ao retomar um rascunho na Etapa 4 (ao abrir/recarregar a tela)
  useEffect(() => {
    if (step === 4 && plannedCoupons.length > 0 && !lastHorusSyncAt && !syncingCouponsStatus) {
      syncPlannedCouponsWithHorus(plannedCoupons, selectedPdv, true);
    }
  }, [step, plannedCoupons, lastHorusSyncAt, syncingCouponsStatus, selectedPdv, syncPlannedCouponsWithHorus]);

  const handleSavePaymentMappingDefault = async () => {
    setSavingPaymentMapping(true);
    try {
      const res = await safeApiFetch<any>(
        `${API_URL}/horus-event-closing/payment-mapping`,
        {
          method: 'POST',
          headers: { ...authHeaders(), 'Content-Type': 'application/json' },
          body: JSON.stringify({
            payment_mapping: paymentMethodMap,
            credit_first_due_days: creditFirstDueDays,
            credit_interval_days: creditIntervalDays,
          }),
        },
        { stage: 'Configuração — Salvar De/Para de Formas de Pagamento', isWriteHorus: false, timeoutMs: 30000 }
      );
      if (res.ok) {
        toast.success('De/Para de formas de pagamento salvo como padrão para próximos fechamentos!');
      }
    } finally {
      setSavingPaymentMapping(false);
    }
  };

  const handleChangePaymentDePara = (canonical: string, newCodForma: number) => {
    const prevCodForma = paymentMethodMap[canonical];
    const newMethod = paymentMethods.find((m) => m.cod_forma === newCodForma);
    const newNomForma = newMethod?.nom_forma || `Forma ${newCodForma}`;

    setPaymentMethodMap((prev) => ({ ...prev, [canonical]: newCodForma }));

    // Atualiza imediatamente todos os cupons PENDENTES (nunca mexe nos já enviados!)
    let updatedCoupons = 0;
    setPlannedCoupons((prev) =>
      prev.map((c) => {
        const st = couponSendState[c.coupon_seq]?.status;
        if (st === 'SENT' || st === 'SKIPPED_DUPLICATE') return c;
        let touched = false;
        const nextPays = c.payments.map((p) => {
          const pCanon = (p.canonical || '').toUpperCase();
          const matchByCanon = pCanon === canonical;
          const matchLegacy = !pCanon && prevCodForma !== undefined && p.cod_forma === prevCodForma;
          if (matchByCanon || matchLegacy) {
            touched = true;
            return { ...p, cod_forma: newCodForma, nom_forma: newNomForma, canonical: pCanon || canonical };
          }
          return p;
        });
        if (!touched) return c;
        updatedCoupons += 1;
        return { ...c, payments: nextPays };
      })
    );

    if (step === 4 && updatedCoupons > 0) {
      toast.success(`${canonical} → ${newCodForma} (${newNomForma}) aplicado em ${updatedCoupons} cupom(ns) pendente(s).`);
    }
  };

  // Lista das formas canônicas relevantes na tela (sempre exibe PIX, CREDITO, DEBITO, DINHEIRO + extras presentes)
  const activeCanonicalPaymentKeys = useMemo(() => {
    const base = ['PIX', 'CREDITO', 'DEBITO', 'DINHEIRO'];
    const extras = new Set<string>();
    for (const c of plannedCoupons) {
      for (const p of c.payments || []) {
        const k = (p.canonical || '').toUpperCase();
        if (k && !base.includes(k)) extras.add(k);
      }
    }
    for (const ov of posPaymentsOverview) {
      const k = (ov.canonical || '').toUpperCase();
      if (k && !base.includes(k)) extras.add(k);
    }
    return [...base, ...Array.from(extras)];
  }, [plannedCoupons, posPaymentsOverview]);

  // ── Etapa 4: Ajuste Manual de Pagamentos por Cupom & Envio ao Horus ────────

  const updateCouponPayment = (
    couponSeq: number,
    payIdx: number,
    field: 'cod_forma' | 'amount' | 'due_date',
    val: any
  ) => {
    setPlannedCoupons((prev) =>
      prev.map((c) => {
        if (c.coupon_seq !== couponSeq) return c;
        const nextPays = c.payments.map((p, idx) => {
          if (idx !== payIdx) return p;
          if (field === 'cod_forma') {
            const m = paymentMethods.find((x) => x.cod_forma === Number(val));
            return { ...p, cod_forma: Number(val), nom_forma: m?.nom_forma || p.nom_forma };
          }
          return { ...p, [field]: val };
        });
        const pTotal = Number(nextPays.reduce((acc, p) => acc + Number(p.amount || 0), 0).toFixed(2));
        return { ...c, payments: nextPays, payments_total: pTotal };
      })
    );
  };

  const addCouponPaymentLine = (couponSeq: number) => {
    const defM = pdvPaymentMethods[0];
    setPlannedCoupons((prev) =>
      prev.map((c) => {
        if (c.coupon_seq !== couponSeq) return c;
        const diff = Math.max(0, Number((c.total_net - c.payments_total).toFixed(2)));
        const nextPays = [
          ...c.payments,
          {
            cod_forma: defM?.cod_forma || 2,
            nom_forma: defM?.nom_forma || 'C CREDITO',
            installment: 1,
            installments_total: 1,
            due_date: c.sale_date || eventBaseDate,
            amount: diff,
          },
        ];
        const pTotal = Number(nextPays.reduce((acc, p) => acc + Number(p.amount || 0), 0).toFixed(2));
        return { ...c, payments: nextPays, payments_total: pTotal };
      })
    );
  };

  const removeCouponPaymentLine = (couponSeq: number, payIdx: number) => {
    setPlannedCoupons((prev) =>
      prev.map((c) => {
        if (c.coupon_seq !== couponSeq) return c;
        const nextPays = c.payments.filter((_, idx) => idx !== payIdx);
        const pTotal = Number(nextPays.reduce((acc, p) => acc + Number(p.amount || 0), 0).toFixed(2));
        return { ...c, payments: nextPays, payments_total: pTotal };
      })
    );
  };

  const isIndividualPosMode = sourceType === 'CRONUZ_POS' && splitMode === 'INDIVIDUAL';

  const isCouponAlreadySent = useCallback(
    (seq: number) => {
      const st = couponSendState[seq]?.status;
      return st === 'SENT' || st === 'SKIPPED_DUPLICATE';
    },
    [couponSendState]
  );

  const pendingCoupons = useMemo(
    () => plannedCoupons.filter((c) => !isCouponAlreadySent(c.coupon_seq)),
    [plannedCoupons, isCouponAlreadySent]
  );

  const selectedPendingCoupons = useMemo(
    () => pendingCoupons.filter((c) => selectedCouponSeqs.includes(c.coupon_seq)),
    [pendingCoupons, selectedCouponSeqs]
  );

  const sentCouponsCount = useMemo(
    () => plannedCoupons.filter((c) => isCouponAlreadySent(c.coupon_seq)).length,
    [plannedCoupons, isCouponAlreadySent]
  );

  const toggleSelectCoupon = (seq: number) => {
    if (isCouponAlreadySent(seq)) return;
    setSelectedCouponSeqs((prev) =>
      prev.includes(seq) ? prev.filter((x) => x !== seq) : [...prev, seq]
    );
  };

  const toggleSelectAllPending = () => {
    const pendingSeqs = pendingCoupons.map((c) => c.coupon_seq);
    const allSelected = pendingSeqs.length > 0 && pendingSeqs.every((s) => selectedCouponSeqs.includes(s));
    if (allSelected) {
      setSelectedCouponSeqs([]);
    } else {
      setSelectedCouponSeqs(pendingSeqs);
    }
  };

  const _postSingleOrBatchCommit = async (
    couponsToSend: PlannedCoupon[],
    opts: {
      isTestCoupon: boolean;
      existingBatchId: number | null;
      skipAlreadySent: boolean;
      includeConsolidatedSaleIds: boolean;
    }
  ) => {
    if (!selectedPdv || !selectedCustomer) {
      throw new Error('PDV ou Cliente não selecionado.');
    }
    const result = await safeApiFetch<any>(
      `${API_URL}/horus-event-closing/commit`,
      {
        method: 'POST',
        headers: { ...authHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: eventTitle.trim() || `Fechamento Evento ${fmtDateBR(eventBaseDate)}`,
          source_type: sourceType,
          source_reference:
            sourceType === 'CRONUZ_POS'
              ? `Sessão PDV #${selectedSessionId}`
              : uploadedFile?.name || null,
          pos_session_id: sourceType === 'CRONUZ_POS' && selectedSessionId ? Number(selectedSessionId) : null,
          template_id: selectedTemplateId ? Number(selectedTemplateId) : null,
          event_base_date: eventBaseDate,
          cod_empresa: selectedPdv.cod_empresa,
          cod_filial: selectedPdv.cod_filial,
          cod_pdve: selectedPdv.cod_pdve,
          nom_pdve: selectedPdv.nom_pdve,
          cod_pdv: selectedPdv.cod_pdv,
          nf_serieparam: selectedPdv.nf_serieparam,
          cod_local: selectedPdv.cod_local,
          nro_caixa: selectedPdv.num_caixa,
          tpo_nf: selectedPdv.tpo_conf || 'NFCe',
          cod_natureza: selectedPdv.cod_natureza || '5.102',
          cod_cli: selectedCustomer.cod_cli,
          nom_cli: selectedCustomer.nom_cli,
          max_coupon_amount: maxCouponAmount,
          split_mode: splitMode,
          requested_coupon_count: splitMode === 'FIXED_COUNT' ? requestedCouponCount : null,
          coupons: couponsToSend,
          is_test_coupon: opts.isTestCoupon,
          financial_adjustment_meta: appliedAdjustmentMeta,
          source_pos_sale_ids: opts.includeConsolidatedSaleIds ? loadedPosSaleIds : null,
          allow_duplicate_pos_sales: includeAlreadySent,
          existing_batch_id: opts.existingBatchId,
          skip_already_sent: opts.skipAlreadySent,
          horus_dispatch_mode: horusDispatchMode,
        }),
      },
      { stage: 'Etapa 4 — Gravação Pré-Salva no PDV Horus (NF_SERIE)', isWriteHorus: true, timeoutMs: 180000 }
    );
    if (!result.ok) {
      throw new Error(result.error.summary || result.error.title);
    }
    return result.data;
  };

  // Envia 1 cupom individual real para homologação (com trava anti-duplicidade)
  const handleSendSingleCouponForApproval = async (coupon: PlannedCoupon) => {
    if (!selectedPdv || !selectedCustomer) return;
    if (isCouponAlreadySent(coupon.coupon_seq)) {
      toast.info(`Cupom #${coupon.coupon_seq} já foi enviado anteriormente (anti-duplicidade ativa).`);
      return;
    }
    if (Math.abs(coupon.total_net - coupon.payments_total) > 0.01) {
      toast.error(`Cupom #${coupon.coupon_seq} tem diferença financeira (${fmtBRL(coupon.total_net - coupon.payments_total)}).`);
      return;
    }
    if (coupon.total_net > maxCouponAmount) {
      toast.error(`Cupom #${coupon.coupon_seq} ultrapassa o teto de ${fmtBRL(maxCouponAmount)}.`);
      return;
    }

    const okConfirm = window.confirm(
      `Enviar APENAS o Cupom #${coupon.coupon_seq} (${coupon.source_coupon_ref || ''} • ${fmtBRL(coupon.total_net)}) para homologação no PDV "${selectedPdv.nom_pdve}" (Caixa ${selectedPdv.num_caixa})?\n\nApós gravado, este cupom ficará travado para nunca ser duplicado.`
    );
    if (!okConfirm) return;

    setSendingSingleSeq(coupon.coupon_seq);
    try {
      const data = await _postSingleOrBatchCommit([coupon], {
        isTestCoupon: false,
        existingBatchId: activeBatchId,
        skipAlreadySent: true,
        includeConsolidatedSaleIds: false,
      });
      if (data.batch_id) setActiveBatchId(data.batch_id);
      const resItem = (data.coupons || [])[0];
      if (resItem) {
        setCouponSendState((prev) => ({
          ...prev,
          [coupon.coupon_seq]: {
            status: resItem.status,
            horus_cod_serie: resItem.horus_cod_serie,
            horus_nf_serie_label: resItem.horus_nf_serie_label,
            error_message: resItem.error_message,
          },
        }));
        if (resItem.status === 'SENT' || resItem.status === 'SKIPPED_DUPLICATE') {
          setSelectedCouponSeqs((prev) => prev.filter((s) => s !== coupon.coupon_seq));
        }
        if (resItem.status === 'SENT') {
          toast.success(
            `Cupom #${coupon.coupon_seq} enviado para homologação! COD_SERIE ${resItem.horus_cod_serie} (travado contra duplicidade).`
          );
          loadContext(true);
        } else if (resItem.status === 'SKIPPED_DUPLICATE') {
          toast.warning(resItem.error_message || 'Este cupom já havia sido enviado anteriormente.');
        } else {
          toast.error(resItem.error_message || 'Falha ao gravar cupom no Horus.');
        }
      }
      setCommitResult((prev: any) => ({
        batch_id: data.batch_id,
        status: data.status,
        sent_ok: (prev?.sent_ok || 0) + (data.sent_ok || 0),
        sent_err: (prev?.sent_err || 0) + (data.sent_err || 0),
        coupons: [
          ...((prev?.coupons || []).filter((x: any) => x.coupon_seq !== coupon.coupon_seq)),
          ...(data.coupons || []),
        ],
      }));
    } catch (e: any) {
      toast.error(e?.message || 'Erro ao enviar cupom individual.');
    } finally {
      setSendingSingleSeq(null);
    }
  };

  // Envia todos os cupons selecionados (apenas pendentes) UM A UM com barra de carregamento real
  const handleSendSelectedCouponsQueue = async () => {
    if (!selectedPdv || !selectedCustomer) return;
    const queue = selectedPendingCoupons;
    if (queue.length === 0) {
      toast.info('Nenhum cupom pendente selecionado para envio.');
      return;
    }

    for (const c of queue) {
      if (Math.abs(c.total_net - c.payments_total) > 0.01) {
        toast.error(`Cupom #${c.coupon_seq} tem diferença financeira (${fmtBRL(c.total_net - c.payments_total)}). Ajuste antes de enviar.`);
        return;
      }
      if (c.total_net > maxCouponAmount) {
        toast.error(`Cupom #${c.coupon_seq} ultrapassa o teto de ${fmtBRL(maxCouponAmount)}.`);
        return;
      }
    }

    const totalVal = queue.reduce((acc, c) => acc + c.total_net, 0);
    const okConfirm = window.confirm(
      `Enviar ${queue.length} cupom(ns) selecionado(s) (${fmtBRL(totalVal)}) no PDV "${selectedPdv.nom_pdve}" (Caixa ${selectedPdv.num_caixa})?\n\nOs cupons serão gravados sequencialmente com proteção anti-duplicidade.`
    );
    if (!okConfirm) return;

    cancelQueueRef.current = false;
    setCommitting(true);
    let currentBatchId = activeBatchId;
    let okCount = 0;
    let skipCount = 0;
    let errCount = 0;

    setQueueProgress({
      active: true,
      current: 0,
      total: queue.length,
      sentOk: 0,
      skippedDup: 0,
      errors: 0,
      currentLabel: `Iniciando envio de ${queue.length} cupom(ns)...`,
    });

    try {
      for (let i = 0; i < queue.length; i++) {
        if (cancelQueueRef.current) {
          toast.info(`Envio pausado pelo operador após ${i} de ${queue.length} cupom(ns).`);
          break;
        }
        const c = queue[i];
        setQueueProgress({
          active: true,
          current: i,
          total: queue.length,
          sentOk: okCount,
          skippedDup: skipCount,
          errors: errCount,
          currentLabel: `Enviando cupom ${i + 1} de ${queue.length} — #${c.coupon_seq} (${c.source_coupon_ref || ''} • ${fmtBRL(c.total_net)})`,
        });

        try {
          const data = await _postSingleOrBatchCommit([c], {
            isTestCoupon: false,
            existingBatchId: currentBatchId,
            skipAlreadySent: true,
            includeConsolidatedSaleIds: false,
          });
          if (data.batch_id) {
            currentBatchId = data.batch_id;
            setActiveBatchId(data.batch_id);
          }
          const resItem = (data.coupons || [])[0];
          if (resItem) {
            setCouponSendState((prev) => ({
              ...prev,
              [c.coupon_seq]: {
                status: resItem.status,
                horus_cod_serie: resItem.horus_cod_serie,
                horus_nf_serie_label: resItem.horus_nf_serie_label,
                error_message: resItem.error_message,
              },
            }));
            if (resItem.status === 'SENT') {
              okCount += 1;
              setSelectedCouponSeqs((prev) => prev.filter((s) => s !== c.coupon_seq));
            } else if (resItem.status === 'SKIPPED_DUPLICATE') {
              skipCount += 1;
              setSelectedCouponSeqs((prev) => prev.filter((s) => s !== c.coupon_seq));
            } else {
              errCount += 1;
            }
            setCommitResult((prev: any) => ({
              batch_id: currentBatchId,
              status: errCount > 0 ? 'PARTIAL_ERROR' : 'SENT',
              sent_ok: (prev?.sent_ok || 0) + (resItem.status === 'SENT' ? 1 : 0),
              sent_err: (prev?.sent_err || 0) + (resItem.status === 'FAILED' ? 1 : 0),
              coupons: [
                ...((prev?.coupons || []).filter((x: any) => x.coupon_seq !== c.coupon_seq)),
                resItem,
              ],
            }));
          }
        } catch (err: any) {
          errCount += 1;
          setCouponSendState((prev) => ({
            ...prev,
            [c.coupon_seq]: {
              status: 'FAILED',
              error_message: err?.message || 'Erro de comunicação',
            },
          }));
        }

        setQueueProgress({
          active: true,
          current: i + 1,
          total: queue.length,
          sentOk: okCount,
          skippedDup: skipCount,
          errors: errCount,
          currentLabel: `Processado ${i + 1} de ${queue.length} cupom(ns)`,
        });
      }

      if (okCount > 0) {
        loadContext(true);
      }
      // Se todos os cupons do fechamento PDV B2B já foram concluídos, limpa o rascunho automático
      if (sourceType === 'CRONUZ_POS' && errCount === 0 && !cancelQueueRef.current) {
        const sentNowSet = new Set(
          Object.entries(couponSendState)
            .filter(([, v]) => v.status === 'SENT' || v.status === 'SKIPPED_DUPLICATE')
            .map(([k]) => Number(k))
        );
        queue.forEach((q) => sentNowSet.add(q.coupon_seq));
        if (plannedCoupons.length > 0 && plannedCoupons.every((cp) => sentNowSet.has(cp.coupon_seq))) {
          clearPosDraft();
        }
      }
      if (errCount === 0) {
        toast.success(
          `Fila concluída! ${okCount} cupom(ns) enviado(s)` +
            (skipCount > 0 ? ` (${skipCount} já enviado(s) protegido(s) contra duplicidade)` : '') +
            '.'
        );
      } else {
        toast.warning(`Concluído com ${okCount} enviado(s), ${skipCount} já enviado(s) e ${errCount} erro(s).`);
      }
    } finally {
      setCommitting(false);
      setTimeout(() => {
        setQueueProgress((prev) => ({ ...prev, active: false }));
      }, 900);
    }
  };

  const handleCommitToHorus = async (onlyFirstAsTest = false) => {
    if (!selectedPdv || !selectedCustomer) return;
    const targetCoupons = onlyFirstAsTest ? plannedCoupons.slice(0, 1) : plannedCoupons;
    if (targetCoupons.length === 0) return;

    // Checa batimento de cada cupom
    for (const c of targetCoupons) {
      if (Math.abs(c.total_net - c.payments_total) > 0.01) {
        toast.error(`Cupom #${c.coupon_seq} tem diferença financeira (${fmtBRL(c.total_net - c.payments_total)}). Ajuste antes de enviar.`);
        return;
      }
      if (c.total_net > maxCouponAmount) {
        toast.error(`Cupom #${c.coupon_seq} ultrapassa o teto de ${fmtBRL(maxCouponAmount)}.`);
        return;
      }
    }

    const confirmMsg = onlyFirstAsTest
      ? `Enviar APENAS o Cupom #1 (${fmtBRL(targetCoupons[0].total_net)}) como VENDA TESTE pré-salva no PDV "${selectedPdv.nom_pdve}" (Caixa ${selectedPdv.num_caixa})?`
      : `Confirmar pré-salvamento de ${targetCoupons.length} cupom(ns) totalizando ${fmtBRL(targetCoupons.reduce((a, b) => a + b.total_net, 0))} no PDV "${selectedPdv.nom_pdve}" (Caixa ${selectedPdv.num_caixa})?`;

    if (!window.confirm(confirmMsg)) return;

    setCommitting(true);
    try {
      // Para lotes grandes (> 3 cupons), envia em blocos sequenciais de 3 cupons no mesmo batch_id
      // para nunca estourar timeout de proxy (504) e exibir progresso real por cupom!
      if (!onlyFirstAsTest && targetCoupons.length > 3) {
        const CHUNK_SIZE = 3;
        cancelQueueRef.current = false;
        let currentBatchId: number | null = null;
        let okCount = 0;
        let errCount = 0;
        const allResults: any[] = [];

        setQueueProgress({
          active: true,
          current: 0,
          total: targetCoupons.length,
          sentOk: 0,
          skippedDup: 0,
          errors: 0,
          currentLabel: `Iniciando gravação de ${targetCoupons.length} cupons no PDV do Horus...`,
        });

        try {
          for (let i = 0; i < targetCoupons.length; i += CHUNK_SIZE) {
            if (cancelQueueRef.current) {
              toast.info(`Gravação pausada após ${i} de ${targetCoupons.length} cupom(ns).`);
              break;
            }
            const chunk = targetCoupons.slice(i, i + CHUNK_SIZE);
            const isLastChunk = i + CHUNK_SIZE >= targetCoupons.length;
            const rangeEnd = Math.min(i + chunk.length, targetCoupons.length);
            setQueueProgress({
              active: true,
              current: i,
              total: targetCoupons.length,
              sentOk: okCount,
              skippedDup: 0,
              errors: errCount,
              currentLabel: `Gravando cupons ${i + 1}–${rangeEnd} de ${targetCoupons.length} no Horus (NF_SERIE / Itens / Parcelas)...`,
            });

            const data = await _postSingleOrBatchCommit(chunk, {
              isTestCoupon: false,
              existingBatchId: currentBatchId,
              skipAlreadySent: true,
              includeConsolidatedSaleIds: sourceType === 'CRONUZ_POS' && isLastChunk,
            });
            if (data.batch_id) currentBatchId = data.batch_id;
            okCount += Number(data.sent_ok || 0);
            errCount += Number(data.sent_err || 0);
            if (Array.isArray(data.coupons)) {
              allResults.push(...data.coupons);
              setCouponSendState((prev) => {
                const next = { ...prev };
                for (const cp of data.coupons) {
                  next[cp.coupon_seq] = {
                    status: cp.status,
                    horus_cod_serie: cp.horus_cod_serie,
                    horus_nf_serie_label: cp.horus_nf_serie_label,
                    error_message: cp.error_message,
                  };
                }
                return next;
              });
            }
            setCommitResult({
              batch_id: currentBatchId,
              status: errCount > 0 ? 'PARTIAL_ERROR' : 'SENT',
              sent_ok: okCount,
              sent_err: errCount,
              coupons: [...allResults],
            });
            setQueueProgress({
              active: true,
              current: rangeEnd,
              total: targetCoupons.length,
              sentOk: okCount,
              skippedDup: 0,
              errors: errCount,
              currentLabel: `Gravado(s) ${rangeEnd} de ${targetCoupons.length} cupom(ns)...`,
            });
          }

          if (errCount === 0 && !cancelQueueRef.current) {
            toast.success(`${okCount} cupom(ns) pré-salvo(s) no PDV do Horus com sucesso!`);
            if (sourceType === 'CRONUZ_POS') {
              clearPosDraft();
            }
            loadContext(true);
          } else if (okCount > 0) {
            toast.warning(`${okCount} enviado(s), ${errCount} com erro. Verifique os detalhes.`);
            loadContext(true);
          }
        } finally {
          setTimeout(() => {
            setQueueProgress((prev) => ({ ...prev, active: false }));
          }, 900);
        }
        return;
      }

      await runWithProgress(
        [
          { pct: 20, label: 'Etapa 1/4: Reservando códigos sequenciais (COD_SERIE) no Horus...' },
          { pct: 45, label: 'Etapa 2/4: Gravando cabeçalhos NF_SERIE (PDVNOV)...' },
          { pct: 70, label: 'Etapa 3/4: Gravando itens (NF_SERIE_ITENS) e tributos IBPT...' },
          { pct: 90, label: 'Etapa 4/4: Gravando financeiro e vencimentos (NF_SERIE_LANCTOS)...' },
        ],
        async () => {
          const data = await _postSingleOrBatchCommit(targetCoupons, {
            isTestCoupon: onlyFirstAsTest,
            existingBatchId: null,
            skipAlreadySent: false,
            includeConsolidatedSaleIds: sourceType === 'CRONUZ_POS',
          });
          setCommitResult(data);
          if (data.sent_err === 0) {
            toast.success(`${data.sent_ok} cupom(ns) pré-salvo(s) no PDV do Horus com sucesso!`);
            if (sourceType === 'CRONUZ_POS' && !onlyFirstAsTest) {
              clearPosDraft();
            }
            loadContext(true);
          } else {
            toast.warning(`${data.sent_ok} enviado(s), ${data.sent_err} com erro. Verifique os detalhes.`);
          }
        }
      );
    } catch (e: any) {
      toast.error(e?.message || 'Erro ao gravar no Horus');
    } finally {
      setCommitting(false);
    }
  };

  // Auto-save contínuo (debounce 400ms) EXCLUSIVO para fechamentos originados no PDV B2B Cronuz
  useEffect(() => {
    if (!draftHydratedRef.current) return;
    if (sourceType !== 'CRONUZ_POS' || !selectedSessionId) return;
    // Não sobrescreve rascunho quando o fechamento inteiro já foi concluído com sucesso
    if (
      commitResult &&
      commitResult.sent_err === 0 &&
      (splitMode !== 'INDIVIDUAL' || (plannedCoupons.length > 0 && pendingCoupons.length === 0))
    ) {
      return;
    }

    const timer = setTimeout(() => {
      try {
        const nowIso = new Date().toISOString();
        const payload = {
          version: 1,
          sourceType: 'CRONUZ_POS',
          savedAt: nowIso,
          step,
          eventTitle,
          eventBaseDate,
          selectedSessionId,
          posDateFrom,
          posDateTo,
          includeAlreadySent,
          posClosingMode,
          items,
          itemsDirty,
          effectiveFinancialTarget,
          adjustmentStrategy,
          appliedAdjustmentMeta,
          individualSales,
          loadedPosSaleIds,
          posPaymentsOverview,
          posOriginalDetectedPayments,
          selectedPdveCode,
          selectedCustomer,
          maxCouponAmount,
          splitMode,
          requestedCouponCount,
          paymentsSummary,
          paymentMethodMap,
          creditFirstDueDays,
          creditIntervalDays,
          plannedCoupons,
          expandedCouponSeq,
          selectedCouponSeqs,
          couponSendState,
          activeBatchId,
        };
        const serialized = JSON.stringify(payload);
        // Trava de segurança de tamanho no localStorage (~3.5 MB)
        if (serialized.length <= 3_500_000) {
          localStorage.setItem(getPosClosingDraftKey(), serialized);
          setPosDraftSavedAt(nowIso);
        }
      } catch {
        // Quota excedida ou modo privado — falha silenciosa sem impactar operação
      }
    }, 400);

    return () => clearTimeout(timer);
  }, [
    sourceType,
    step,
    eventTitle,
    eventBaseDate,
    selectedSessionId,
    posDateFrom,
    posDateTo,
    includeAlreadySent,
    posClosingMode,
    items,
    itemsDirty,
    effectiveFinancialTarget,
    adjustmentStrategy,
    appliedAdjustmentMeta,
    individualSales,
    loadedPosSaleIds,
    posPaymentsOverview,
    posOriginalDetectedPayments,
    selectedPdveCode,
    selectedCustomer,
    maxCouponAmount,
    splitMode,
    requestedCouponCount,
    paymentsSummary,
    paymentMethodMap,
    creditFirstDueDays,
    creditIntervalDays,
    plannedCoupons,
    expandedCouponSeq,
    selectedCouponSeqs,
    couponSendState,
    activeBatchId,
    commitResult,
    pendingCoupons.length,
  ]);

  const resetWizard = () => {
    clearPosDraft();
    setStep(1);
    setStageError(null);
    uploadedFileSnapshotRef.current = null;
    setSelectedSessionId('');
    setPosDateFrom('');
    setPosDateTo('');
    setItems([]);
    setIndividualSales([]);
    setPlannedCoupons([]);
    setCommitResult(null);
    setPaymentsSummary([]);
    setUploadedFile(null);
    setInspectData(null);
    setEventTitle('');
    setHorusDispatchMode('AUTO');
    setEffectiveFinancialTarget(0);
    setPreAdjustmentItems(null);
    setAppliedAdjustmentMeta(null);
    setLoadedPosSaleIds([]);
    setPosPaymentsOverview([]);
    setPosOriginalDetectedPayments([]);
    setShowCronuzFinancialAdjust(false);
    setShowCronuzMethodMapOverride(false);
    setSelectedCouponSeqs([]);
    setCouponSendState({});
    setActiveBatchId(null);
  };

  // ── Renderização ───────────────────────────────────────────────────────────

  if (loadingContext) {
    return (
      <div className="p-6 flex flex-col items-center justify-center min-h-[60vh] gap-3">
        <Loader2 className="w-8 h-8 animate-spin text-emerald-600" />
        <p className="text-sm font-medium text-slate-600 dark:text-slate-300">
          Conectando ao Horus Direct e carregando parametrizações de PDV das filiais...
        </p>
      </div>
    );
  }

  if (contextError) {
    return (
      <div className="p-4 md:p-6 max-w-3xl mx-auto">
        <div className="rounded-2xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 p-6 space-y-3">
          <div className="flex items-center gap-2 text-rose-700 dark:text-rose-300">
            <XCircle className="w-5 h-5" />
            <h2 className="text-base font-bold">Não foi possível abrir o Fechamento de Eventos</h2>
          </div>
          <p className="text-sm text-rose-700/90 dark:text-rose-300/90">{contextError}</p>
          <button
            type="button"
            onClick={() => loadContext()}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-rose-600 text-white text-sm font-semibold hover:bg-rose-700 transition-colors cursor-pointer"
          >
            <RefreshCw className="w-4 h-4" />
            Tentar novamente
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-3 sm:p-5 md:p-6 max-w-[1440px] mx-auto space-y-5">
      {/* Header Principal */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <div className="p-2 rounded-xl bg-emerald-100 dark:bg-emerald-950 text-emerald-700 dark:text-emerald-300">
              <Ticket className="w-5 h-5" />
            </div>
            <h1 className="text-lg sm:text-xl font-bold text-slate-900 dark:text-white">
              Fechamento de Eventos — PDV Horus Direct
            </h1>
            <span className="px-2.5 py-0.5 text-xs font-bold rounded-full bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
              NFC-e / PDVNOV
            </span>
          </div>
          <p className="text-[13px] text-slate-600 dark:text-slate-400 mt-1">
            Importe vendas de eventos (PDV B2B ou planilha terceirizada), valide divergências, rateie o financeiro pela data da venda e pré-salve direto no PDV do Horus.
          </p>
        </div>

        {/* Seletor de Aba: Novo Fechamento vs Histórico */}
        <div className="inline-flex rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-1 self-start sm:self-auto">
          <button
            type="button"
            onClick={() => setMainTab('wizard')}
            className={`px-3.5 py-2 rounded-lg text-[13px] font-semibold inline-flex items-center gap-2 transition-colors cursor-pointer ${
              mainTab === 'wizard'
                ? 'bg-emerald-600 text-white shadow-sm'
                : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
            }`}
          >
            <Sparkles className="w-4 h-4" />
            Novo Fechamento
          </button>
          <button
            type="button"
            onClick={() => setMainTab('history')}
            className={`px-3.5 py-2 rounded-lg text-[13px] font-semibold inline-flex items-center gap-2 transition-colors cursor-pointer ${
              mainTab === 'history'
                ? 'bg-emerald-600 text-white shadow-sm'
                : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
            }`}
          >
            <History className="w-4 h-4" />
            Histórico & Status Horus
          </button>
        </div>
      </div>

      {/* Barra de Progresso Real por Etapa */}
      {progressActive && (
        <div className="rounded-2xl border border-emerald-200 dark:border-emerald-900 bg-emerald-50/80 dark:bg-emerald-950/40 p-4 space-y-2 shadow-sm">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-emerald-900 dark:text-emerald-200 text-[13px] font-semibold">
              <Loader2 className="w-4 h-4 animate-spin text-emerald-600" />
              <span>{progressLabel}</span>
            </div>
            <span className="text-xs font-bold text-emerald-700 dark:text-emerald-300 font-mono">
              {progressPercent}%
            </span>
          </div>
          <div className="w-full h-2.5 rounded-full bg-emerald-200/70 dark:bg-emerald-900/60 overflow-hidden">
            <div
              className="h-full bg-emerald-600 rounded-full transition-all duration-300"
              style={{ width: `${progressPercent}%` }}
            />
          </div>
        </div>
      )}

      {/* Painel Persistente de Diagnóstico Claro de Erros & Segurança da Operação */}
      {stageError && (
        <div
          className={`rounded-2xl border p-4 sm:p-5 space-y-3 shadow-sm ${
            stageError.severity === 'warning'
              ? 'border-amber-300 dark:border-amber-800 bg-amber-50/80 dark:bg-amber-950/30'
              : 'border-rose-300 dark:border-rose-800 bg-rose-50/80 dark:bg-rose-950/30'
          }`}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-2.5">
              {stageError.severity === 'warning' ? (
                <AlertTriangle className="w-5 h-5 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
              ) : (
                <XCircle className="w-5 h-5 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5" />
              )}
              <div className="space-y-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <span
                    className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                      stageError.severity === 'warning'
                        ? 'bg-amber-200/80 text-amber-900 dark:bg-amber-900 dark:text-amber-200'
                        : 'bg-rose-200/80 text-rose-900 dark:bg-rose-900 dark:text-rose-200'
                    }`}
                  >
                    {stageError.stage}
                  </span>
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                    {stageError.title}
                  </h3>
                </div>
                <p className="text-[13px] text-slate-800 dark:text-slate-200 leading-relaxed">
                  {stageError.summary}
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setStageError(null)}
              className="px-2.5 py-1 rounded-lg border border-slate-300 dark:border-slate-700 bg-white/80 dark:bg-slate-900 text-xs font-bold text-slate-700 dark:text-slate-200 hover:bg-white cursor-pointer shrink-0"
            >
              Fechar
            </button>
          </div>

          {stageError.causes.length > 0 && (
            <div className="rounded-xl bg-white/80 dark:bg-slate-900/80 border border-slate-200/80 dark:border-slate-800 p-3 space-y-1">
              <p className="text-xs font-bold text-slate-700 dark:text-slate-300">O que pode causar isso:</p>
              <ul className="list-disc pl-5 space-y-0.5 text-[13px] text-slate-700 dark:text-slate-300">
                {stageError.causes.map((c, idx) => (
                  <li key={idx}>{c}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
            <div className="space-y-1">
              <p className="text-[13px] font-semibold text-slate-900 dark:text-white">
                O que fazer agora: <span className="font-normal">{stageError.action}</span>
              </p>
              <p
                className={`inline-flex items-center gap-1.5 text-xs font-bold ${
                  stageError.isWriteHorus
                    ? 'text-amber-800 dark:text-amber-300'
                    : 'text-emerald-700 dark:text-emerald-400'
                }`}
              >
                {stageError.isWriteHorus ? (
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                ) : (
                  <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                )}
                <span>{stageError.safetyNote}</span>
              </p>
            </div>
            {stageError.isWriteHorus && (
              <button
                type="button"
                onClick={() => {
                  setStageError(null);
                  setMainTab('history');
                }}
                className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-900 dark:bg-white text-white dark:text-slate-900 text-[13px] font-semibold shrink-0 cursor-pointer"
              >
                <History className="w-4 h-4" />
                Abrir Histórico & Status Horus
              </button>
            )}
          </div>

          {stageError.technical && (
            <details className="text-xs text-slate-500 dark:text-slate-400">
              <summary className="cursor-pointer font-semibold hover:text-slate-700">
                Ver detalhe técnico (para suporte)
              </summary>
              <p className="mt-1 font-mono break-all bg-white/70 dark:bg-slate-950 p-2 rounded-lg border border-slate-200 dark:border-slate-800">
                {stageError.technical}
              </p>
            </details>
          )}
        </div>
      )}

      {mainTab === 'wizard' ? (
        <div className="space-y-5">
          {/* Banner de Progresso Salvo / Retomado Automaticamente (somente PDV B2B Cronuz) */}
          {sourceType === 'CRONUZ_POS' && posDraftRestoredBanner ? (
            <div className="rounded-2xl border border-indigo-200 dark:border-indigo-900 bg-indigo-50/70 dark:bg-indigo-950/30 px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
              <div className="flex items-start sm:items-center gap-2.5">
                <CheckCircle2 className="w-5 h-5 text-indigo-600 dark:text-indigo-400 shrink-0 mt-0.5 sm:mt-0" />
                <div className="text-[13px] text-slate-800 dark:text-slate-200">
                  <span className="font-bold text-indigo-900 dark:text-indigo-200">
                    Fechamento do PDV B2B retomado automaticamente
                  </span>{' '}
                  — você parou na <strong>Etapa {posDraftRestoredBanner.step}</strong> ({posDraftRestoredBanner.title} • salvo às{' '}
                  {fmtTimeBR(posDraftRestoredBanner.savedAt)}).
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => setPosDraftRestoredBanner(null)}
                  className="px-3 py-1.5 rounded-lg border border-indigo-300 dark:border-indigo-800 bg-white dark:bg-slate-900 text-indigo-700 dark:text-indigo-300 text-xs font-bold hover:bg-indigo-50 cursor-pointer"
                >
                  Continuar
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (window.confirm('Descartar o fechamento em andamento do PDV B2B e começar do zero?')) {
                      resetWizard();
                      toast.info('Rascunho descartado. Você pode iniciar um novo fechamento.');
                    }
                  }}
                  className="px-3 py-1.5 rounded-lg border border-rose-300 dark:border-rose-800 bg-white dark:bg-slate-900 text-rose-700 dark:text-rose-300 text-xs font-bold hover:bg-rose-50 cursor-pointer"
                >
                  Descartar e começar do zero
                </button>
              </div>
            </div>
          ) : sourceType === 'CRONUZ_POS' && selectedSessionId && posDraftSavedAt ? (
            <div className="rounded-xl border border-emerald-200/80 dark:border-emerald-900/60 bg-emerald-50/40 dark:bg-emerald-950/20 px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="inline-flex items-center gap-2 text-emerald-800 dark:text-emerald-300 font-semibold">
                <span className="w-2 h-2 rounded-full bg-emerald-500" />
                Progresso do PDV B2B salvo automaticamente às {fmtTimeBR(posDraftSavedAt)} — se sair ou recarregar, você retoma exatamente desta etapa.
              </span>
              <button
                type="button"
                onClick={() => {
                  if (window.confirm('Descartar o fechamento em andamento do PDV B2B e começar do zero?')) {
                    resetWizard();
                    toast.info('Rascunho descartado.');
                  }
                }}
                className="text-xs font-bold text-slate-600 dark:text-slate-300 hover:text-rose-600 underline cursor-pointer"
              >
                Descartar rascunho
              </button>
            </div>
          ) : null}

          {/* Stepper Horizontal */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-2 sm:gap-3">
            {[
              { n: 1, title: '1. Origem das Vendas', sub: 'PDV B2B ou Planilha' },
              { n: 2, title: '2. Conferência & Divergências', sub: 'ISBN, Capa, Saldo e Ajustes' },
              { n: 3, title: '3. PDV Horus & Rateio', sub: 'Caixa, Cliente, Teto e Pagto' },
              { n: 4, title: '4. Prévia & Gravação', sub: 'Pré-Salvar no Horus (PDVNOV)' },
            ].map((st) => {
              const isCurrent = step === st.n;
              const isDone = step > st.n;
              const canJump = st.n < step || (st.n === 2 && items.length > 0) || (st.n === 3 && items.length > 0) || (st.n === 4 && plannedCoupons.length > 0);
              return (
                <button
                  key={st.n}
                  type="button"
                  disabled={!canJump && !isCurrent}
                  onClick={() => canJump && setStep(st.n as 1 | 2 | 3 | 4)}
                  className={`text-left rounded-2xl border p-3 sm:p-3.5 transition-all ${
                    isCurrent
                      ? 'border-emerald-600 bg-emerald-50/70 dark:bg-emerald-950/30 shadow-sm'
                      : isDone
                      ? 'border-emerald-200 dark:border-emerald-900/70 bg-white dark:bg-slate-900 cursor-pointer hover:border-emerald-400'
                      : 'border-slate-200 dark:border-slate-800 bg-white/70 dark:bg-slate-900/50 opacity-65'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className={`text-[13px] font-bold ${isCurrent ? 'text-emerald-800 dark:text-emerald-300' : 'text-slate-800 dark:text-slate-200'}`}>
                      {st.title}
                    </span>
                    {isDone && <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />}
                  </div>
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{st.sub}</p>
                </button>
              );
            })}
          </div>

          {/* ================= ETAPA 1: ORIGEM ================= */}
          {step === 1 && (
            <div className="space-y-5">
              {/* Seleção da Origem */}
              <div className="space-y-2">
                <p className="text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-400">
                  Selecione a Origem das Vendas para Iniciar o Fechamento:
                </p>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  {[
                    {
                      id: 'CRONUZ_POS' as const,
                      icon: MonitorSmartphone,
                      title: 'PDV B2B (Sessões & Eventos)',
                      badge: `${posSessions.length} evento(s)`,
                      desc: 'Selecione o evento e período do PDV B2B, veja dias abertos/fechados e processe cupom a cupom ou no valor total.',
                    },
                    {
                      id: 'SPREADSHEET_CONSOLIDATED' as const,
                      icon: FileSpreadsheet,
                      title: 'Planilha Consolidada (Terceirizado)',
                      badge: 'Excel / CSV',
                      desc: 'Relatório Excel/CSV de sistema terceirizado (ex: Feira POA) com resumo de itens + formas de pagamento para rateio.',
                    },
                    {
                      id: 'SPREADSHEET_INDIVIDUAL' as const,
                      icon: Layers,
                      title: 'Planilha de Cupons Individuais',
                      badge: 'Excel / CSV',
                      desc: 'Planilha contendo coluna de Nº do Cupom, Data da Venda e Forma de Pagamento para gerar cupons 1 a 1.',
                    },
                  ].map((opt) => {
                    const Icon = opt.icon;
                    const active = sourceType === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => setSourceType(opt.id)}
                        className={`text-left rounded-2xl border p-4 transition-all cursor-pointer ${
                          active
                            ? 'border-emerald-600 bg-emerald-50/70 dark:bg-emerald-950/30 ring-2 ring-emerald-500/20'
                            : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:border-slate-300'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2.5">
                            <div className={`p-2 rounded-xl ${active ? 'bg-emerald-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'}`}>
                              <Icon className="w-5 h-5" />
                            </div>
                            <span className="text-sm font-bold text-slate-900 dark:text-white">{opt.title}</span>
                          </div>
                          <span className={`px-2 py-0.5 rounded-full text-xs font-bold shrink-0 ${active ? 'bg-emerald-600 text-white' : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'}`}>
                            {opt.badge}
                          </span>
                        </div>
                        <p className="text-[13px] text-slate-600 dark:text-slate-400 mt-2 leading-relaxed">
                          {opt.desc}
                        </p>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Identificação do Fechamento */}
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 sm:p-5 space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  <div className="md:col-span-2">
                    <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                      Nome / Identificação do Evento
                    </label>
                    <input
                      type="text"
                      value={eventTitle}
                      onChange={(e) => setEventTitle(e.target.value)}
                      placeholder="Ex: Feira do Livro POA — 30/10 a 15/11"
                      className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                      Data Base da Venda no Evento
                    </label>
                    <input
                      type="date"
                      value={eventBaseDate}
                      onChange={(e) => setEventBaseDate(e.target.value)}
                      className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white"
                    />
                  </div>
                </div>

                {/* Origem: PDV Cronuz */}
                {sourceType === 'CRONUZ_POS' ? (
                  <div className="pt-2 border-t border-slate-100 dark:border-slate-800 space-y-4">
                    <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                      <div className="md:col-span-2">
                        <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                          Sessão / Evento do PDV B2B *
                        </label>
                        <select
                          value={selectedSessionId}
                          onChange={(e) => {
                            const val = e.target.value;
                            setSelectedSessionId(val);
                            setPosDateFrom('');
                            setPosDateTo('');
                            const found = posSessions.find((x) => String(x.id) === val);
                            if (found) {
                              setEventTitle(`PDV B2B — ${found.title}`);
                              if (found.first_sale_date) setEventBaseDate(found.first_sale_date);
                            }
                          }}
                          className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white"
                        >
                          <option value="">Selecione um evento / sessão do PDV...</option>
                          {posSessions.map((s) => {
                            const stLabel =
                              s.closing_status === 'CLOSED'
                                ? 'FECHADO'
                                : s.closing_status === 'PARTIAL'
                                ? `PARCIAL ${s.closed_sales_count}/${s.total_sales_count}`
                                : s.closing_status === 'EMPTY'
                                ? 'SEM VENDAS'
                                : 'ABERTO';
                            const rangeTxt =
                              s.first_sale_date && s.last_sale_date
                                ? s.first_sale_date === s.last_sale_date
                                  ? ` • ${fmtDateBR(s.first_sale_date)}`
                                  : ` • ${fmtDateBR(s.first_sale_date)} a ${fmtDateBR(s.last_sale_date)}`
                                : '';
                            return (
                              <option key={s.id} value={s.id}>
                                [{stLabel}] #{s.id} — {s.title} ({s.total_sales_count} vendas • {fmtBRL(s.total_sales_amount)}){rangeTxt}
                              </option>
                            );
                          })}
                        </select>
                      </div>
                      <div>
                        <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                          Data Inicial (Período)
                        </label>
                        <input
                          type="date"
                          value={posDateFrom}
                          onChange={(e) => setPosDateFrom(e.target.value)}
                          className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                          Data Final (Período)
                        </label>
                        <input
                          type="date"
                          value={posDateTo}
                          onChange={(e) => setPosDateTo(e.target.value)}
                          className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                        />
                      </div>
                    </div>

                    {/* Painel de Status do Evento e Período (Dia a Dia) */}
                    {selectedSessionId && (
                      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-4 space-y-3">
                        {loadingPosPeriod ? (
                          <div className="flex items-center gap-2 text-[13px] text-slate-500">
                            <Loader2 className="w-4 h-4 animate-spin text-emerald-600" />
                            Verificando status de fechamento do evento e período...
                          </div>
                        ) : posPeriodStatus ? (
                          <>
                            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                              <div className="flex items-center gap-2 flex-wrap">
                                <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                                  Status do Período Selecionado
                                </h3>
                                {posPeriodStatus.period_summary.status === 'CLOSED' ? (
                                  <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                                    PERÍODO JÁ FECHADO NO HORUS
                                  </span>
                                ) : posPeriodStatus.period_summary.status === 'PARTIAL' ? (
                                  <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                                    PARCIALMENTE FECHADO
                                  </span>
                                ) : posPeriodStatus.period_summary.status === 'OPEN' ? (
                                  <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-300">
                                    EM ABERTO (PENDENTE)
                                  </span>
                                ) : (
                                  <span className="px-2.5 py-0.5 rounded-full text-xs font-bold bg-slate-200 text-slate-700">
                                    SEM VENDAS NO PERÍODO
                                  </span>
                                )}
                              </div>
                              {(posDateFrom || posDateTo) && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setPosDateFrom('');
                                    setPosDateTo('');
                                  }}
                                  className="text-xs font-bold text-emerald-700 dark:text-emerald-400 hover:underline cursor-pointer self-start sm:self-auto"
                                >
                                  Ver evento completo (limpar período)
                                </button>
                              )}
                            </div>

                            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-3">
                                <p className="text-xs text-slate-500 font-semibold">Total no Período</p>
                                <p className="text-sm font-bold text-slate-900 dark:text-white mt-0.5">
                                  {posPeriodStatus.period_summary.total_sales} venda(s) • {fmtBRL(posPeriodStatus.period_summary.total_amount)}
                                </p>
                              </div>
                              <div className="rounded-xl bg-emerald-50/70 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-900 p-3">
                                <p className="text-xs text-emerald-700 dark:text-emerald-400 font-semibold">Já Fechado no Horus</p>
                                <p className="text-sm font-bold text-emerald-800 dark:text-emerald-300 mt-0.5">
                                  {posPeriodStatus.period_summary.closed_sales} venda(s) • {fmtBRL(posPeriodStatus.period_summary.closed_amount)}
                                </p>
                              </div>
                              <div className="rounded-xl bg-amber-50/70 dark:bg-amber-950/20 border border-amber-200 dark:border-amber-900 p-3">
                                <p className="text-xs text-amber-700 dark:text-amber-400 font-semibold">Pendente de Fechamento</p>
                                <p className="text-sm font-bold text-amber-900 dark:text-amber-300 mt-0.5">
                                  {posPeriodStatus.period_summary.pending_sales} venda(s) • {fmtBRL(posPeriodStatus.period_summary.pending_amount)}
                                </p>
                              </div>
                            </div>

                            {/* Quebra Dia a Dia clicável */}
                            {posPeriodStatus.days.length > 0 && (
                              <div className="space-y-1.5">
                                <p className="text-xs font-bold text-slate-600 dark:text-slate-400">
                                  Dias com venda neste evento (clique em um dia para filtrar o período):
                                </p>
                                <div className="flex flex-wrap gap-2">
                                  {posPeriodStatus.days.map((d) => {
                                    const selected = posDateFrom === d.date && posDateTo === d.date;
                                    return (
                                      <button
                                        key={d.date}
                                        type="button"
                                        onClick={() => {
                                          setPosDateFrom(d.date);
                                          setPosDateTo(d.date);
                                          setEventBaseDate(d.date);
                                        }}
                                        className={`px-3 py-2 rounded-xl border text-left transition-all cursor-pointer ${
                                          selected
                                            ? 'border-emerald-600 bg-emerald-50 dark:bg-emerald-950/40 ring-2 ring-emerald-500/20'
                                            : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-emerald-400'
                                        }`}
                                      >
                                        <div className="flex items-center gap-2">
                                          <span className="text-xs font-bold font-mono text-slate-900 dark:text-white">
                                            {fmtDateBR(d.date)}
                                          </span>
                                          <span
                                            className={`px-1.5 py-0.5 rounded text-xs font-bold ${
                                              d.status === 'CLOSED'
                                                ? 'bg-emerald-100 text-emerald-800'
                                                : d.status === 'PARTIAL'
                                                ? 'bg-amber-100 text-amber-800'
                                                : 'bg-sky-100 text-sky-800'
                                            }`}
                                          >
                                            {d.status === 'CLOSED'
                                              ? 'Fechado'
                                              : d.status === 'PARTIAL'
                                              ? `Parcial (${d.closed_sales}/${d.total_sales})`
                                              : 'Aberto'}
                                          </span>
                                        </div>
                                        <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5 font-mono">
                                          {d.total_sales} vendas • {fmtBRL(d.total_amount)}
                                          {d.pending_sales > 0 && d.closed_sales > 0 ? ` (Pend: ${fmtBRL(d.pending_amount)})` : ''}
                                        </p>
                                      </button>
                                    );
                                  })}
                                </div>
                              </div>
                            )}
                          </>
                        ) : null}
                      </div>
                    )}

                    {/* Modo de Fechamento do PDV Cronuz: Cupom a Cupom vs Valor Total */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <button
                        type="button"
                        onClick={() => setPosClosingMode('INDIVIDUAL')}
                        className={`text-left rounded-xl border p-3.5 transition-all cursor-pointer ${
                          posClosingMode === 'INDIVIDUAL'
                            ? 'border-emerald-600 bg-emerald-50/70 dark:bg-emerald-950/30 ring-2 ring-emerald-500/20'
                            : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-slate-300'
                        }`}
                      >
                        <p className="text-[13px] font-bold text-slate-900 dark:text-white">
                          Cupom a Cupom (1 para 1 — Recomendado)
                        </p>
                        <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">
                          Gera 1 pré-venda no Horus por venda do PDV B2B, levando todos os dados exatos (itens, data real da venda, split MISTO e parcelas).
                        </p>
                      </button>

                      <button
                        type="button"
                        onClick={() => setPosClosingMode('AUTO_CAP')}
                        className={`text-left rounded-xl border p-3.5 transition-all cursor-pointer ${
                          posClosingMode === 'AUTO_CAP'
                            ? 'border-emerald-600 bg-emerald-50/70 dark:bg-emerald-950/30 ring-2 ring-emerald-500/20'
                            : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-slate-300'
                        }`}
                      >
                        <p className="text-[13px] font-bold text-slate-900 dark:text-white">
                          Fechar Valor Total (Consolidado até R$ 10k / N vendas)
                        </p>
                        <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">
                          Agrupa todas as vendas do período selecionado em poucos cupons (respeitando o teto ou qtd fixa), preservando formas/parcelas e permitindo ajuste financeiro inteligente.
                        </p>
                      </button>
                    </div>

                    <label className="inline-flex items-center gap-2 text-[13px] text-slate-600 dark:text-slate-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={includeAlreadySent}
                        onChange={(e) => setIncludeAlreadySent(e.target.checked)}
                        className="rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
                      />
                      Incluir vendas já fechadas anteriormente no Horus (desmarcado = traz apenas pendentes do período)
                    </label>
                  </div>
                ) : (
                  /* Origem: Planilha Excel / CSV */
                  <div className="pt-2 border-t border-slate-100 dark:border-slate-800 space-y-4">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-end">
                      <div>
                        <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                          Modelo de Mapeamento Salvo (Opcional)
                        </label>
                        <div className="flex items-center gap-2">
                          <select
                            value={selectedTemplateId}
                            onChange={(e) => handleApplyTemplate(e.target.value)}
                            className="flex-1 min-w-0 px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                          >
                            <option value="">Detecção automática (novo modelo)</option>
                            {templates.map((t) => (
                              <option key={t.id} value={t.id}>
                                {t.name} ({t.mode === 'INDIVIDUAL_COUPONS' ? 'Cupons Individuais' : 'Consolidado'})
                              </option>
                            ))}
                          </select>
                          {selectedTemplateId && (
                            <button
                              type="button"
                              onClick={() => handleDeleteTemplate(Number(selectedTemplateId))}
                              title="Excluir modelo selecionado"
                              className="p-2.5 rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/30 text-rose-600 dark:text-rose-400 hover:bg-rose-100 cursor-pointer shrink-0"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          )}
                        </div>
                      </div>

                      <div>
                        <input
                          ref={fileInputRef}
                          type="file"
                          accept=".xlsx,.xlsm,.xls,.csv"
                          onChange={(e) => handleFileSelected(e.target.files?.[0] || null)}
                          className="hidden"
                        />
                        <button
                          type="button"
                          onClick={() => fileInputRef.current?.click()}
                          className="w-full px-4 py-2.5 rounded-xl border-2 border-dashed border-emerald-400 dark:border-emerald-700 bg-emerald-50/50 dark:bg-emerald-950/20 text-emerald-800 dark:text-emerald-300 text-[13px] font-semibold inline-flex items-center justify-center gap-2 hover:bg-emerald-100/60 transition-colors cursor-pointer"
                        >
                          <Upload className="w-4 h-4" />
                          {uploadedFile
                            ? `Arquivo: ${uploadedFile.name} (${(uploadedFile.size / 1024).toFixed(0)} KB)`
                            : 'Selecionar Planilha (.xlsx ou .csv — máx. 10 MB)'}
                        </button>
                      </div>
                    </div>

                    {/* Mapeamento de Colunas após inspeção */}
                    {inspectData && (
                      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40 p-4 space-y-4">
                        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                          <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                            Mapeamento de Colunas — Vínculo Obrigatório por ISBN
                          </h3>
                          <button
                            type="button"
                            onClick={() => {
                              setShowSaveTemplateBox((v) => {
                                const next = !v;
                                if (next && selectedTemplateId && !newTemplateName.trim()) {
                                  const existing = templates.find((t) => String(t.id) === selectedTemplateId);
                                  if (existing) setNewTemplateName(existing.name);
                                }
                                return next;
                              });
                            }}
                            className="inline-flex items-center gap-1.5 text-[13px] font-semibold text-emerald-700 dark:text-emerald-400 hover:underline cursor-pointer"
                          >
                            <Save className="w-4 h-4" />
                            {selectedTemplateId ? 'Atualizar ou salvar novo modelo' : 'Salvar como modelo padrão'}
                          </button>
                        </div>

                        {showSaveTemplateBox && (
                          <div className="flex flex-col sm:flex-row gap-2 p-3 rounded-xl bg-white dark:bg-slate-900 border border-emerald-200 dark:border-emerald-900">
                            <input
                              type="text"
                              value={newTemplateName}
                              onChange={(e) => setNewTemplateName(e.target.value)}
                              placeholder="Nome do modelo (ex: Contrato USP / Feira POA)"
                              className="flex-1 px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 text-[13px] bg-white dark:bg-slate-950"
                            />
                            {selectedTemplateId && (
                              <button
                                type="button"
                                disabled={savingTemplate}
                                onClick={() => handleSaveTemplate(Number(selectedTemplateId))}
                                className="px-4 py-2 rounded-lg border border-emerald-600 text-emerald-700 dark:text-emerald-300 text-[13px] font-semibold hover:bg-emerald-50 dark:hover:bg-emerald-950/30 disabled:opacity-50 cursor-pointer"
                              >
                                {savingTemplate ? 'Salvando...' : 'Atualizar Selecionado'}
                              </button>
                            )}
                            <button
                              type="button"
                              disabled={savingTemplate}
                              onClick={() => handleSaveTemplate(null)}
                              className="px-4 py-2 rounded-lg bg-emerald-600 text-white text-[13px] font-semibold hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
                            >
                              {savingTemplate ? 'Salvando...' : 'Salvar Novo Modelo'}
                            </button>
                          </div>
                        )}

                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                          <div>
                            <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                              Aba de Itens
                            </label>
                            <select
                              value={sheetName}
                              onChange={(e) => {
                                setSheetName(e.target.value);
                                if (uploadedFile) handleFileSelected(uploadedFile, e.target.value, headerRow);
                              }}
                              className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px]"
                            >
                              {(inspectData.sheet_names || []).map((sn: string) => (
                                <option key={sn} value={sn}>{sn}</option>
                              ))}
                            </select>
                          </div>
                          <div>
                            <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                              Aba de Pagamentos (Opcional)
                            </label>
                            <select
                              value={paymentSheetName}
                              onChange={(e) => setPaymentSheetName(e.target.value)}
                              className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px]"
                            >
                              <option value="">Nenhuma (informar manualmente)</option>
                              {(inspectData.sheet_names || []).map((sn: string) => (
                                <option key={sn} value={sn}>{sn}</option>
                              ))}
                            </select>
                          </div>
                          <div>
                            <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                              Linha do Cabeçalho
                            </label>
                            <input
                              type="number"
                              min={1}
                              max={30}
                              value={headerRow}
                              onChange={(e) => {
                                const v = Math.max(1, Number(e.target.value) || 1);
                                setHeaderRow(v);
                                if (uploadedFile) handleFileSelected(uploadedFile, sheetName, v);
                              }}
                              className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px]"
                            />
                          </div>
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                          {[
                            { key: 'isbn', label: 'ISBN / EAN (Obrigatório) *' },
                            { key: 'quantity', label: 'Quantidade Vendida *' },
                            { key: 'net_value', label: 'Valor Líquido Vendido *' },
                            { key: 'gross_value', label: 'Valor Bruto / Capa (Opc.)' },
                            { key: 'description', label: 'Descrição / Título (Opc.)' },
                            { key: 'returned_qty', label: 'Qtd. Devolvida (Opc.)' },
                            ...(sourceType === 'SPREADSHEET_INDIVIDUAL'
                              ? [
                                  { key: 'coupon_ref', label: 'Nº / ID do Cupom *' },
                                  { key: 'sale_date', label: 'Data da Venda' },
                                  { key: 'payment_method', label: 'Forma de Pagamento' },
                                  { key: 'installments', label: 'Parcelas (Nx)' },
                                ]
                              : []),
                          ].map((f) => (
                            <div key={f.key}>
                              <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                                {f.label}
                              </label>
                              <select
                                value={colMapping[f.key] || ''}
                                onChange={(e) => setColMapping((prev) => ({ ...prev, [f.key]: e.target.value }))}
                                className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px]"
                              >
                                <option value="">— Não mapeado —</option>
                                {(inspectData.headers || []).map((h: string) => (
                                  <option key={h} value={h}>{h}</option>
                                ))}
                              </select>
                            </div>
                          ))}

                          <div>
                            <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                              Tipo do Valor Vendido
                            </label>
                            <select
                              value={colMapping.net_value_type || 'TOTAL'}
                              onChange={(e) => setColMapping((prev) => ({ ...prev, net_value_type: e.target.value }))}
                              className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px]"
                            >
                              <option value="TOTAL">Valor Total da Linha (Qtd × Unit.)</option>
                              <option value="UNIT">Valor Unitário</option>
                            </select>
                          </div>
                        </div>

                        {/* Preview rápido das 5 primeiras linhas */}
                        {inspectData.preview_rows?.length > 0 && (
                          <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                            <table className="w-full text-left border-collapse">
                              <thead className="bg-slate-100 dark:bg-slate-800">
                                <tr>
                                  {(inspectData.headers || []).slice(0, 8).map((h: string) => (
                                    <th key={h} className="px-3 py-2 text-xs font-bold text-slate-700 dark:text-slate-300 whitespace-nowrap">
                                      {h}
                                    </th>
                                  ))}
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                                {inspectData.preview_rows.slice(0, 5).map((r: any, idx: number) => (
                                  <tr key={idx}>
                                    {(inspectData.headers || []).slice(0, 8).map((h: string) => (
                                      <td key={h} className="px-3 py-1.5 text-[13px] text-slate-700 dark:text-slate-300 whitespace-nowrap max-w-[220px] truncate">
                                        {r[h]}
                                      </td>
                                    ))}
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}

                <div className="flex justify-end pt-2">
                  <button
                    type="button"
                    disabled={progressActive}
                    onClick={handleLoadAndValidateSource}
                    className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 text-white text-sm font-semibold hover:bg-emerald-700 disabled:opacity-50 transition-colors cursor-pointer"
                  >
                    Carregar e Validar no Horus
                    <ArrowRight className="w-4 h-4" />
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* ================= ETAPA 2: CONFERÊNCIA & DIVERGÊNCIAS ================= */}
          {step === 2 && (
            <div className="space-y-4">
              {/* KPIs de Conferência */}
              <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5">
                  <p className="text-xs font-semibold text-slate-500">Total de Linhas</p>
                  <p className="text-lg font-bold text-slate-900 dark:text-white mt-0.5">{itemStats.totalRows}</p>
                </div>
                <div className="rounded-2xl border border-rose-200 dark:border-rose-900 bg-rose-50/60 dark:bg-rose-950/20 p-3.5">
                  <p className="text-xs font-semibold text-rose-700 dark:text-rose-300">Divergências (Erros)</p>
                  <p className="text-lg font-bold text-rose-700 dark:text-rose-300 mt-0.5">{itemStats.errors}</p>
                </div>
                <div className="rounded-2xl border border-amber-200 dark:border-amber-900 bg-amber-50/60 dark:bg-amber-950/20 p-3.5">
                  <p className="text-xs font-semibold text-amber-700 dark:text-amber-300">Alertas Informativos</p>
                  <p className="text-lg font-bold text-amber-700 dark:text-amber-300 mt-0.5">{itemStats.warnings}</p>
                </div>
                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5">
                  <p className="text-xs font-semibold text-slate-500">Exemplares Válidos</p>
                  <p className="text-lg font-bold text-slate-900 dark:text-white mt-0.5">{itemStats.totalQty}</p>
                </div>
                <div className="rounded-2xl border border-emerald-200 dark:border-emerald-900 bg-emerald-50/60 dark:bg-emerald-950/20 p-3.5 col-span-2 lg:col-span-1">
                  <p className="text-xs font-semibold text-emerald-700 dark:text-emerald-300">Total Líquido Válido</p>
                  <p className="text-lg font-bold text-emerald-800 dark:text-emerald-300 mt-0.5">{fmtBRL(itemStats.totalNet)}</p>
                </div>
              </div>

              {/* Card: Conciliação Inteligente pelo Financeiro Efetivado (recolhido por padrão para PDV Cronuz) */}
              {sourceType === 'CRONUZ_POS' && !showCronuzFinancialAdjust && !appliedAdjustmentMeta ? (
                <div className="rounded-2xl border border-emerald-200 dark:border-emerald-900/70 bg-emerald-50/60 dark:bg-emerald-950/20 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div className="flex items-start gap-2.5">
                    <CheckCircle2 className="w-5 h-5 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                          Financeiro replicado automaticamente do PDV B2B
                        </h3>
                        <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 font-mono">
                          {fmtBRL(itemStats.totalNet)}
                        </span>
                      </div>
                      <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">
                        Os valores dos itens, formas de pagamento, parcelas e datas já vêm 100% fiéis ao que foi lançado no caixa do PDV B2B.
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowCronuzFinancialAdjust(true)}
                    className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 text-[13px] font-semibold hover:bg-slate-50 dark:hover:bg-slate-800 shrink-0 cursor-pointer"
                  >
                    <Sparkles className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                    Ajustar valor (opcional)
                  </button>
                </div>
              ) : (
                <div className="rounded-2xl border border-indigo-200 dark:border-indigo-900/70 bg-gradient-to-r from-indigo-50/70 via-white to-emerald-50/50 dark:from-indigo-950/30 dark:via-slate-900 dark:to-emerald-950/20 p-4 space-y-3">
                  <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <Sparkles className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                        <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                          Financeiro Efetivado (Ajuste Inteligente dos Itens)
                        </h3>
                        <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300">
                          Folga até capa: {fmtBRL(itemStats.totalCoverHeadroom)}
                        </span>
                      </div>
                      <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">
                        Informe o valor real recebido (cartões, PIX, dinheiro). O motor escolhe os melhores itens com maior folga até o preço de capa e aplica a diferença para fechar o financeiro no centavo.
                      </p>
                    </div>

                    <div className="flex items-center gap-2 flex-wrap self-start lg:self-auto">
                      {appliedAdjustmentMeta && (
                        <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-xl bg-emerald-100/80 dark:bg-emerald-950/60 border border-emerald-300 dark:border-emerald-800 text-xs font-bold text-emerald-900 dark:text-emerald-200">
                          <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                          <span>
                            Ajustado ({appliedAdjustmentMeta.adjusted_items_count} itens): {fmtBRL(appliedAdjustmentMeta.original_total)} → {fmtBRL(appliedAdjustmentMeta.final_total)} ({appliedAdjustmentMeta.delta >= 0 ? '+' : ''}{fmtBRL(appliedAdjustmentMeta.delta)})
                          </span>
                        </div>
                      )}
                      {sourceType === 'CRONUZ_POS' && !appliedAdjustmentMeta && (
                        <button
                          type="button"
                          onClick={() => setShowCronuzFinancialAdjust(false)}
                          className="text-xs font-semibold text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 underline cursor-pointer"
                        >
                          Recolher
                        </button>
                      )}
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-3 items-end">
                    <div className="lg:col-span-3">
                      <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                        Valor Financeiro Efetivado (Alvo)
                      </label>
                      <CurrencyInput
                        value={effectiveFinancialTarget}
                        onChangeValue={(v) => setEffectiveFinancialTarget(v)}
                        prefixStr="R$ "
                        className="w-full px-3 py-2 rounded-xl border border-indigo-300 dark:border-indigo-700 bg-white dark:bg-slate-950 font-mono text-[13px] font-bold text-slate-900 dark:text-white"
                      />
                    </div>

                    <div className="lg:col-span-2">
                      <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                        Diferença vs Itens
                      </label>
                      {(() => {
                        const diff = Number((effectiveFinancialTarget - itemStats.totalNet).toFixed(2));
                        const isZero = Math.abs(diff) <= 0.009;
                        return (
                          <div
                            className={`px-3 py-2 rounded-xl border font-mono text-[13px] font-bold text-center ${
                              isZero
                                ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300'
                                : diff > 0
                                ? 'border-indigo-200 bg-indigo-50 text-indigo-800 dark:border-indigo-900 dark:bg-indigo-950/40 dark:text-indigo-300'
                                : 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300'
                            }`}
                          >
                            {isZero ? 'R$ 0,00 (Batido)' : `${diff > 0 ? '+' : ''}${fmtBRL(diff)}`}
                          </div>
                        );
                      })()}
                    </div>

                    <div className="lg:col-span-4">
                      <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                        Estratégia de Distribuição
                      </label>
                      <select
                        value={adjustmentStrategy}
                        onChange={(e) => setAdjustmentStrategy(e.target.value as any)}
                        className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                      >
                        <option value="SMART_RANDOM">Aleatório Inteligente (melhores itens c/ folga de capa)</option>
                        <option value="SMART_PROPORTIONAL">Proporcional Suave (todos os itens c/ folga de capa)</option>
                      </select>
                    </div>

                    <div className="lg:col-span-3 flex items-center gap-2">
                      <button
                        type="button"
                        disabled={applyingTarget || effectiveFinancialTarget <= 0 || itemStats.totalNet <= 0}
                        onClick={handleApplyFinancialTarget}
                        className="flex-1 inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 text-white text-[13px] font-semibold hover:bg-indigo-700 disabled:opacity-50 transition-colors cursor-pointer"
                      >
                        {applyingTarget ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
                        Aplicar
                      </button>
                      {preAdjustmentItems && (
                        <button
                          type="button"
                          onClick={handleUndoFinancialTarget}
                          className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 text-[13px] font-semibold hover:bg-slate-50 cursor-pointer"
                        >
                          Desfazer
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* Barra de Filtros e Ações de Correção */}
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2">
                    {[
                      { id: 'ALL' as const, label: `Todos (${itemStats.totalRows})` },
                      { id: 'ERROR' as const, label: `Erros (${itemStats.errors})` },
                      { id: 'WARNING' as const, label: `Alertas (${itemStats.warnings})` },
                      { id: 'OK' as const, label: `OK (${itemStats.ok})` },
                    ].map((tab) => (
                      <button
                        key={tab.id}
                        type="button"
                        onClick={() => setItemFilter(tab.id)}
                        className={`px-3 py-1.5 rounded-lg text-[13px] font-semibold transition-colors cursor-pointer ${
                          itemFilter === tab.id
                            ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900'
                            : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200'
                        }`}
                      >
                        {tab.label}
                      </button>
                    ))}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <div className="relative">
                      <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        value={itemSearch}
                        onChange={(e) => setItemSearch(e.target.value)}
                        placeholder="Filtrar ISBN ou título..."
                        className="pl-9 pr-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] w-56"
                      />
                    </div>
                    {itemStats.errors > 0 && (
                      <button
                        type="button"
                        onClick={removeAllErrorRows}
                        className="px-3 py-1.5 rounded-lg bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300 text-[13px] font-semibold hover:bg-rose-200 cursor-pointer"
                      >
                        Remover linhas com erro
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={progressActive}
                      onClick={() => handleRevalidateItems()}
                      className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-[13px] font-semibold cursor-pointer ${
                        itemsDirty
                          ? 'bg-amber-500 text-white hover:bg-amber-600'
                          : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-200'
                      }`}
                    >
                      <RefreshCw className="w-4 h-4" />
                      {itemsDirty ? 'Revalidar Alterações no Horus' : 'Revalidar Horus'}
                    </button>
                  </div>
                </div>

                {/* Tabela Editável Estilo Planilha */}
                <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-700">
                      <tr>
                        <th className="px-3 py-2.5 text-xs font-bold text-slate-600 dark:text-slate-300">Status</th>
                        <th className="px-3 py-2.5 text-xs font-bold text-slate-600 dark:text-slate-300">ISBN (Editável)</th>
                        <th className="px-3 py-2.5 text-xs font-bold text-slate-600 dark:text-slate-300">Título / Cód. Horus</th>
                        <th className="px-3 py-2.5 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Qtd</th>
                        <th className="px-3 py-2.5 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Capa Horus</th>
                        <th className="px-3 py-2.5 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Valor Líq. Total</th>
                        <th className="px-3 py-2.5 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Unit. Líq.</th>
                        <th className="px-3 py-2.5 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Saldo Local</th>
                        <th className="px-3 py-2.5 text-xs font-bold text-slate-600 dark:text-slate-300">Divergências</th>
                        <th className="px-3 py-2.5 text-xs font-bold text-slate-600 dark:text-slate-300 text-center">Ação</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                      {filteredItems.map((it) => (
                        <tr
                          key={it.row_id}
                          className={
                            it.status === 'ERROR'
                              ? 'bg-rose-50/50 dark:bg-rose-950/20'
                              : it.status === 'WARNING'
                              ? 'bg-amber-50/40 dark:bg-amber-950/10'
                              : 'bg-white dark:bg-slate-900'
                          }
                        >
                          <td className="px-3 py-2 whitespace-nowrap">
                            {it.status === 'ERROR' ? (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-bold bg-rose-100 text-rose-700">
                                <XCircle className="w-3.5 h-3.5" /> Erro
                              </span>
                            ) : it.status === 'WARNING' ? (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-bold bg-amber-100 text-amber-800">
                                <AlertTriangle className="w-3.5 h-3.5" /> Alerta
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-700">
                                <CheckCircle2 className="w-3.5 h-3.5" /> OK
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2">
                            <input
                              type="text"
                              value={it.isbn}
                              onChange={(e) => updateItemField(it.row_id, 'isbn', e.target.value)}
                              className="w-36 px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-[13px]"
                            />
                          </td>
                          <td className="px-3 py-2 max-w-[260px]">
                            <p className="text-[13px] font-semibold text-slate-900 dark:text-white truncate">
                              {it.description || it.source_description || '—'}
                            </p>
                            <p className="text-xs text-slate-500 font-mono">
                              {it.cod_item ? `Cód. Horus: ${it.cod_item}` : 'Sem vínculo no Horus'}
                              {it.coupon_ref ? ` • Ref: ${it.coupon_ref}` : ''}
                            </p>
                          </td>
                          <td className="px-3 py-2 text-right">
                            <input
                              type="number"
                              min={0}
                              value={it.quantity}
                              onChange={(e) => updateItemField(it.row_id, 'quantity', Math.max(0, Number(e.target.value) || 0))}
                              className="w-16 px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-right font-mono text-[13px]"
                            />
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-[13px] text-slate-600 dark:text-slate-300 whitespace-nowrap">
                            {fmtBRL(it.horus_cover_price)}
                          </td>
                          <td className="px-3 py-2 text-right">
                            <div className="flex flex-col items-end gap-0.5">
                              <CurrencyInput
                                value={it.net_total}
                                onChangeValue={(v) => updateItemField(it.row_id, 'net_total', v)}
                                prefixStr="R$ "
                                className="w-28 px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-right font-mono text-[13px]"
                              />
                              {it.financial_adjustment_delta !== undefined && Math.abs(it.financial_adjustment_delta) >= 0.01 && (
                                <span
                                  className={`text-xs font-mono font-bold ${
                                    it.financial_adjustment_delta > 0
                                      ? 'text-indigo-700 dark:text-indigo-400'
                                      : 'text-amber-700 dark:text-amber-400'
                                  }`}
                                >
                                  {it.financial_adjustment_delta > 0 ? '+' : ''}
                                  {fmtBRL(it.financial_adjustment_delta)}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-[13px] text-slate-700 dark:text-slate-200 whitespace-nowrap">
                            {fmtBRL(it.unit_net)}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-[13px] whitespace-nowrap">
                            <span className={it.saldo_local < it.quantity ? 'text-amber-700 font-bold' : 'text-slate-700 dark:text-slate-300'}>
                              {it.saldo_local}
                            </span>
                          </td>
                          <td className="px-3 py-2 max-w-[280px]">
                            {it.divergences.length === 0 ? (
                              <span className="text-xs text-slate-400">—</span>
                            ) : (
                              <div className="space-y-1">
                                {it.divergences.map((d, di) => (
                                  <p
                                    key={di}
                                    className={`text-xs leading-snug ${
                                      d.level === 'ERROR' ? 'text-rose-700 dark:text-rose-300 font-semibold' : 'text-amber-700 dark:text-amber-300'
                                    }`}
                                  >
                                    • {d.message}
                                  </p>
                                ))}
                              </div>
                            )}
                          </td>
                          <td className="px-3 py-2 text-center">
                            <button
                              type="button"
                              onClick={() => removeItemRow(it.row_id)}
                              title="Remover linha"
                              className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950 cursor-pointer"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {/* Rodapé Etapa 2 */}
                <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3 pt-2">
                  <button
                    type="button"
                    onClick={() => setStep(1)}
                    className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 text-sm font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 cursor-pointer"
                  >
                    <ArrowLeft className="w-4 h-4" />
                    Voltar à Origem
                  </button>

                  <button
                    type="button"
                    disabled={itemStats.errors > 0 || items.length === 0 || itemsDirty}
                    onClick={() => {
                      if (paymentsSummary.length === 0 && splitMode !== 'INDIVIDUAL') {
                        const defM = pdvPaymentMethods[0];
                        setPaymentsSummary([
                          {
                            id: `pay-${Date.now()}`,
                            cod_forma: defM?.cod_forma || 2,
                            nom_forma: defM?.nom_forma || 'C CREDITO',
                            amount: itemStats.totalNet,
                            installments: 1,
                            first_due_days: defM?.canonical === 'CREDITO' ? 30 : 0,
                            interval_days: 30,
                            base_date: eventBaseDate,
                          },
                        ]);
                      }
                      setStep(3);
                    }}
                    className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 text-white text-sm font-semibold hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
                  >
                    {itemsDirty
                      ? 'Clique em Revalidar antes de avançar'
                      : itemStats.errors > 0
                      ? `Resolva ${itemStats.errors} erro(s) para avançar`
                      : 'Avançar para PDV Horus & Rateio'}
                    <ArrowRight className="w-4 h-4" />
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* ================= ETAPA 3: DESTINO HORUS & RATEIO ================= */}
          {step === 3 && (
            <div className="space-y-5">
              {/* Card 1: Parametrização do PDV + Cliente do Horus */}
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 sm:p-5 space-y-5">
                <div className="flex items-center gap-2">
                  <Building2 className="w-5 h-5 text-emerald-600" />
                  <h2 className="text-base font-bold text-slate-900 dark:text-white">
                    Destino no Horus ERP (Filtrado pelas Filiais do Seller)
                  </h2>
                </div>

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                  {/* Seletor de PDV */}
                  <div className="space-y-2.5">
                    <label className="block text-xs font-bold text-slate-700 dark:text-slate-300">
                      Configuração do Caixa / PDV (CONFIGURACAO_PDVE) *
                    </label>
                    <select
                      value={selectedPdveCode ?? ''}
                      onChange={(e) => handleSelectPdv(Number(e.target.value))}
                      className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] font-semibold"
                    >
                      <option value="">Selecione o PDV do Horus...</option>
                      {pdvs.map((p) => (
                        <option key={p.cod_pdve} value={p.cod_pdve}>
                          {p.nom_pdve} — Emp {p.cod_empresa}/Fil {p.cod_filial} • Caixa {p.num_caixa} ({p.tpo_conf})
                        </option>
                      ))}
                    </select>

                    {selectedPdv && (
                      <div className="rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-3 grid grid-cols-2 gap-2 text-xs">
                        <div>
                          <span className="text-slate-500">Filial:</span>{' '}
                          <span className="font-bold text-slate-800 dark:text-slate-200">{selectedPdv.nom_filial}</span>
                        </div>
                        <div>
                          <span className="text-slate-500">Local Estoque:</span>{' '}
                          <span className="font-bold text-slate-800 dark:text-slate-200">
                            {selectedPdv.cod_local} — {selectedPdv.nom_local}
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-500">Série Fiscal:</span>{' '}
                          <span className="font-bold text-slate-800 dark:text-slate-200">
                            {selectedPdv.nf_serieparam} ({selectedPdv.desc_serieparam})
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-500">CFOP / Saldo:</span>{' '}
                          <span className="font-bold text-slate-800 dark:text-slate-200">
                            {selectedPdv.cod_natureza} • {selectedPdv.valida_saldo ? 'Exige Saldo' : 'Livre'}
                          </span>
                        </div>
                      </div>
                    )}

                    <div className="pt-1 space-y-1">
                      <label className="block text-xs font-bold text-slate-700 dark:text-slate-300">
                        Modo de Fila no PDV do Horus
                      </label>
                      <select
                        value={horusDispatchMode}
                        onChange={(e) => setHorusDispatchMode(e.target.value as 'AUTO' | 'DIRECT_PDV' | 'ENVIO_CAIXA_CNF')}
                        className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] font-medium"
                      >
                        <option value="AUTO">
                          Automático pela origem —{' '}
                          {sourceType === 'CRONUZ_POS'
                            ? 'Envio ao Caixa (ENVIO_CAIXA + CNF)'
                            : 'Pré-Venda Direta no PDV (Padrão Planilha)'}
                        </option>
                        <option value="DIRECT_PDV">
                          Pré-Venda Direta no PDV (RESPONSAVEL = Usuário)
                        </option>
                        <option value="ENVIO_CAIXA_CNF">
                          Envio ao Caixa / CNF (RESPONSAVEL = ENVIO_CAIXA)
                        </option>
                      </select>
                      <p className="text-xs text-slate-500">
                        {horusDispatchMode === 'ENVIO_CAIXA_CNF' ||
                        (horusDispatchMode === 'AUTO' && sourceType === 'CRONUZ_POS')
                          ? 'Vinculado automaticamente à fila ENVIO_CAIXA com rastreio CNF (padrão PDV B2B).'
                          : 'Pré-salvo direto na tela do caixa com o usuário logado (padrão para planilhas).'}
                      </p>
                    </div>
                  </div>

                  {/* Seletor / Pesquisa de Cliente */}
                  <div className="space-y-2.5 relative">
                    <div className="flex items-center justify-between gap-2">
                      <label className="block text-xs font-bold text-slate-700 dark:text-slate-300">
                        Cliente vinculado às Vendas no Horus *
                      </label>
                      <button
                        type="button"
                        onClick={() => setShowQuickCustomerModal(true)}
                        className="inline-flex items-center gap-1 text-xs font-bold text-emerald-700 dark:text-emerald-400 hover:underline cursor-pointer"
                      >
                        <UserPlus className="w-3.5 h-3.5" />
                        Novo Cliente (Modelo Cód. 1)
                      </button>
                    </div>

                    <div className="relative">
                      <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        value={customerSearch}
                        onFocus={() => setShowCustomerDropdown(true)}
                        onChange={(e) => {
                          setCustomerSearch(e.target.value);
                          setShowCustomerDropdown(true);
                        }}
                        placeholder="Pesquisar cliente no Horus por nome, código ou CPF..."
                        className="w-full pl-10 pr-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                      />
                    </div>

                    {showCustomerDropdown && (
                      <div className="absolute z-30 left-0 right-0 mt-1 max-h-60 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl divide-y divide-slate-100 dark:divide-slate-800">
                        {searchingCustomers ? (
                          <div className="p-3 text-center text-xs text-slate-500">Pesquisando no Horus...</div>
                        ) : customerResults.length === 0 ? (
                          <div className="p-3 text-center text-xs text-slate-500">Nenhum cliente encontrado.</div>
                        ) : (
                          customerResults.map((c) => (
                            <button
                              key={c.cod_cli}
                              type="button"
                              onClick={() => {
                                setSelectedCustomer(c);
                                setCustomerSearch('');
                                setShowCustomerDropdown(false);
                              }}
                              className="w-full text-left px-3.5 py-2.5 hover:bg-emerald-50 dark:hover:bg-emerald-950/30 flex items-center justify-between gap-2 cursor-pointer"
                            >
                              <div>
                                <div className="flex items-center gap-2 flex-wrap">
                                  <p className="text-[13px] font-semibold text-slate-900 dark:text-white">
                                    {c.cod_cli} — {c.nom_cli}
                                  </p>
                                  {c.sta_aprov_fin === 'N' && (
                                    <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-amber-100 text-amber-800">
                                      Fin. pendente no Horus
                                    </span>
                                  )}
                                </div>
                                <p className="text-xs text-slate-500">
                                  {c.cpf || c.cnpj || 'Sem CPF/CNPJ (Consumidor)'}
                                </p>
                              </div>
                              {selectedCustomer?.cod_cli === c.cod_cli && (
                                <Check className="w-4 h-4 text-emerald-600" />
                              )}
                            </button>
                          ))
                        )}
                      </div>
                    )}

                    {selectedCustomer && (
                      <div className="rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900 p-3 space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <div>
                            <p className="text-xs font-semibold text-emerald-700 dark:text-emerald-400">Cliente Selecionado</p>
                            <p className="text-[13px] font-bold text-emerald-950 dark:text-emerald-200">
                              {selectedCustomer.cod_cli} — {selectedCustomer.nom_cli}
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={() => setSelectedCustomer({ cod_cli: 1, nom_cli: 'CONSUMIDORES DIVERSOS', sta_aprov_fin: 'S' })}
                            className="text-xs font-semibold text-emerald-700 dark:text-emerald-300 underline cursor-pointer"
                          >
                            Usar Cód. 1
                          </button>
                        </div>
                        {selectedCustomer.sta_aprov_fin === 'N' && (
                          <div className="rounded-lg border border-amber-300 bg-amber-50 dark:bg-amber-950/40 dark:border-amber-800 px-2.5 py-1.5 text-xs text-amber-900 dark:text-amber-200 flex items-center gap-1.5">
                            <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                            <span>
                              Atenção: este cliente está com aprovação financeira pendente (<code>STA_APROV_FIN = N</code>) no Horus. Verifique se não é um cadastro duplicado antes de enviar ao PDV.
                            </span>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Card 2: Regras de Divisão de Cupons & Financeiro */}
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 sm:p-5 space-y-5">
                <div className="flex items-center gap-2">
                  <CreditCard className="w-5 h-5 text-emerald-600" />
                  <h2 className="text-base font-bold text-slate-900 dark:text-white">
                    Divisão de Cupons (Teto R$ 10.000) & Rateio Financeiro
                  </h2>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                  <div>
                    <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                      Estratégia de Geração
                    </label>
                    <select
                      value={splitMode}
                      onChange={(e) => setSplitMode(e.target.value as any)}
                      className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] font-semibold"
                    >
                      <option value="AUTO_CAP">Automático (respeitar teto)</option>
                      <option value="FIXED_COUNT">Quantidade Fixa de Vendas</option>
                      {(sourceType === 'CRONUZ_POS' || sourceType === 'SPREADSHEET_INDIVIDUAL') && (
                        <option value="INDIVIDUAL">Cupons Individuais (1 para 1)</option>
                      )}
                    </select>
                  </div>

                  <div>
                    <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                      Teto Máximo por Cupom
                    </label>
                    <CurrencyInput
                      value={maxCouponAmount}
                      onChangeValue={(v) => setMaxCouponAmount(v || 10000)}
                      prefixStr="R$ "
                      className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] font-mono font-bold"
                    />
                  </div>

                  {splitMode === 'FIXED_COUNT' && (
                    <div>
                      <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                        Quantas Vendas Gerar?
                      </label>
                      <input
                        type="number"
                        min={1}
                        max={200}
                        value={requestedCouponCount}
                        onChange={(e) => setRequestedCouponCount(Math.max(1, Number(e.target.value) || 1))}
                        className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] font-mono font-bold"
                      />
                    </div>
                  )}

                  {sourceType === 'CRONUZ_POS' ? (
                    <div>
                      <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                        Data Base Financeira
                      </label>
                      <div className="px-3.5 py-2.5 rounded-xl border border-emerald-200 dark:border-emerald-900 bg-emerald-50/60 dark:bg-emerald-950/30 text-[13px] font-semibold text-emerald-800 dark:text-emerald-300 flex items-center gap-2">
                        <Calendar className="w-4 h-4 shrink-0" />
                        <span>Data real de cada venda</span>
                      </div>
                    </div>
                  ) : (
                    <div>
                      <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                        Data Base da Venda (Evento)
                      </label>
                      <input
                        type="date"
                        value={eventBaseDate}
                        onChange={(e) => {
                          setEventBaseDate(e.target.value);
                          setPaymentsSummary((prev) => prev.map((p) => ({ ...p, base_date: e.target.value })));
                        }}
                        className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                      />
                    </div>
                  )}
                </div>

                {/* Financeiro Consolidado vs Replicado PDV Cronuz / De-Para Individual */}
                {splitMode === 'INDIVIDUAL' ? (
                  <div className="space-y-4">
                    {/* Bloco Replicado Automaticamente do PDV B2B */}
                    {sourceType === 'CRONUZ_POS' && (
                      <div className="rounded-xl border border-emerald-200 dark:border-emerald-900/70 bg-emerald-50/50 dark:bg-emerald-950/20 p-4 space-y-3">
                        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                          <div>
                            <div className="flex items-center gap-2 flex-wrap">
                              <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                              <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                                Financeiro Replicado Automaticamente do PDV B2B
                              </h3>
                              <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                                {individualSales.length} cupom(ns) • {fmtBRL(itemStats.totalNet)}
                              </span>
                            </div>
                            <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">
                              Cada cupom replica exatamente a forma de pagamento, parcelamento, divisões mistas e a data real da venda registrada no PDV B2B. Se precisar alterar algum lançamento pontual, você pode editar direto na Etapa 4 (Prévia).
                            </p>
                          </div>
                        </div>

                        {posPaymentsOverview.length > 0 && (
                          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
                            {posPaymentsOverview.map((ov, idx) => {
                              const mappedCod = paymentMethodMap[ov.canonical];
                              const mappedMethod = paymentMethods.find((m) => m.cod_forma === mappedCod);
                              return (
                                <div
                                  key={`${ov.canonical}-${ov.installments}-${idx}`}
                                  className="rounded-xl border border-emerald-200/80 dark:border-emerald-900 bg-white dark:bg-slate-900 px-3 py-2.5 flex items-center justify-between gap-2"
                                >
                                  <div className="min-w-0">
                                    <p className="text-[13px] font-bold text-slate-900 dark:text-white truncate">
                                      {ov.label}
                                    </p>
                                    <p className="text-xs text-slate-500 truncate">
                                      {ov.count} lanç. {mappedMethod ? `• Horus: ${mappedMethod.cod_forma}` : ''}
                                    </p>
                                  </div>
                                  <span className="font-mono text-[13px] font-bold text-emerald-700 dark:text-emerald-300 shrink-0">
                                    {fmtBRL(ov.amount)}
                                  </span>
                                </div>
                              );
                            })}
                          </div>
                        )}

                        <div className="pt-2 border-t border-emerald-200/70 dark:border-emerald-900/60 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600 dark:text-slate-400">
                            <span className="font-semibold text-slate-700 dark:text-slate-300">Mapeamento Horus ativo:</span>
                            {['PIX', 'DEBITO', 'CREDITO', 'DINHEIRO'].map((canon) => {
                              const cod = paymentMethodMap[canon];
                              const mObj = paymentMethods.find((m) => m.cod_forma === cod);
                              return (
                                <span key={canon} className="font-mono">
                                  {canon}→{mObj ? `${mObj.cod_forma}-${mObj.nom_forma}` : cod || '—'}
                                </span>
                              );
                            })}
                            <span className="font-mono">
                              Crédito: +{creditFirstDueDays}/{creditIntervalDays}d
                            </span>
                          </div>
                          <button
                            type="button"
                            onClick={() => setShowCronuzMethodMapOverride((v) => !v)}
                            className="text-xs font-bold text-emerald-700 dark:text-emerald-400 hover:underline self-start sm:self-auto shrink-0 cursor-pointer"
                          >
                            {showCronuzMethodMapOverride ? 'Ocultar mapeamento Horus' : 'Alterar mapeamento Horus / prazos (opcional)'}
                          </button>
                        </div>
                      </div>
                    )}

                    {/* De-Para Horus (sempre visível para Planilha Individual; opcional/expansível para PDV Cronuz) */}
                    {(sourceType !== 'CRONUZ_POS' || showCronuzMethodMapOverride) && (
                      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40 p-4 space-y-4">
                        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                          <div>
                            <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                              De-Para de Formas de Pagamento → Horus (Modo Individual)
                            </h3>
                            <p className="text-xs text-slate-500 mt-0.5">
                              À vista (Dinheiro/PIX/Débito) usa sempre a data real da venda. Crédito parcelado calcula +{creditFirstDueDays}/+{creditFirstDueDays + creditIntervalDays}d a partir da data da venda.
                            </p>
                          </div>
                          <button
                            type="button"
                            disabled={savingPaymentMapping}
                            onClick={handleSavePaymentMappingDefault}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-emerald-400 bg-white dark:bg-slate-900 text-emerald-700 dark:text-emerald-300 text-xs font-bold hover:bg-emerald-50 disabled:opacity-50 self-start cursor-pointer"
                          >
                            {savingPaymentMapping ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                            Salvar De/Para padrão
                          </button>
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                          {activeCanonicalPaymentKeys.map((canon) => (
                            <div key={canon}>
                              <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                                {sourceType === 'CRONUZ_POS' ? `${canon} (PDV B2B) → Horus` : `${canon} → Horus`}
                              </label>
                              <select
                                value={paymentMethodMap[canon] || ''}
                                onChange={(e) => handleChangePaymentDePara(canon, Number(e.target.value))}
                                className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px]"
                              >
                                {pdvPaymentMethods.map((m) => (
                                  <option key={m.cod_forma} value={m.cod_forma}>
                                    {m.cod_forma} — {m.nom_forma}
                                  </option>
                                ))}
                              </select>
                            </div>
                          ))}
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 max-w-md">
                          <div>
                            <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                              Crédito — 1º Vencimento (dias após venda)
                            </label>
                            <input
                              type="number"
                              min={0}
                              value={creditFirstDueDays}
                              onChange={(e) => setCreditFirstDueDays(Math.max(0, Number(e.target.value) || 0))}
                              className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-mono"
                            />
                          </div>
                          <div>
                            <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                              Crédito — Intervalo entre Parcelas (dias)
                            </label>
                            <input
                              type="number"
                              min={1}
                              value={creditIntervalDays}
                              onChange={(e) => setCreditIntervalDays(Math.max(1, Number(e.target.value) || 30))}
                              className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-mono"
                            />
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="space-y-3">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2 flex-wrap">
                          <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                            Resumo Financeiro do Evento (Rateado entre os Cupons)
                          </h3>
                          {sourceType === 'CRONUZ_POS' && (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                              <CheckCircle2 className="w-3.5 h-3.5" />
                              Replicado do PDV B2B (editável)
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-slate-500 mt-0.5">
                          Total dos Itens: <strong>{fmtBRL(itemStats.totalNet)}</strong> • Total Pagamentos:{' '}
                          <strong>{fmtBRL(paymentsSummaryTotal)}</strong> •{' '}
                          <span className={Math.abs(financialDiff) <= 0.01 ? 'text-emerald-600 font-bold' : 'text-rose-600 font-bold'}>
                            Diferença: {fmtBRL(financialDiff)}
                          </span>
                        </p>
                      </div>
                      <div className="flex items-center gap-2 flex-wrap self-start">
                        {sourceType === 'CRONUZ_POS' && posOriginalDetectedPayments.length > 0 && (
                          <button
                            type="button"
                            onClick={() => {
                              applyDetectedPayments(posOriginalDetectedPayments, eventBaseDate);
                              toast.success('Financeiro restaurado conforme lançado no PDV B2B.');
                            }}
                            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-emerald-300 dark:border-emerald-800 bg-emerald-50/70 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300 text-[13px] font-semibold hover:bg-emerald-100 cursor-pointer"
                          >
                            <RefreshCw className="w-4 h-4" />
                            Restaurar do PDV
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={addPaymentSummaryRow}
                          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-900 dark:bg-white text-white dark:text-slate-900 text-[13px] font-semibold cursor-pointer"
                        >
                          <Plus className="w-4 h-4" />
                          Adicionar Forma
                        </button>
                      </div>
                    </div>

                    <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800">
                      <table className="w-full text-left border-collapse">
                        <thead className="bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-700">
                          <tr>
                            <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">Forma no Horus</th>
                            <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">Valor Total</th>
                            <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">Parcelas</th>
                            <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">1º Venc. (dias)</th>
                            <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">Data da Venda</th>
                            <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300 text-center">Remover</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                          {paymentsSummary.map((p) => (
                            <tr key={p.id}>
                              <td className="px-3 py-2">
                                <select
                                  value={p.cod_forma}
                                  onChange={(e) => {
                                    const cf = Number(e.target.value);
                                    const m = paymentMethods.find((x) => x.cod_forma === cf);
                                    setPaymentsSummary((prev) =>
                                      prev.map((x) =>
                                        x.id === p.id
                                          ? {
                                              ...x,
                                              cod_forma: cf,
                                              nom_forma: m?.nom_forma || x.nom_forma,
                                              first_due_days: m?.canonical === 'CREDITO' ? 30 : 0,
                                            }
                                          : x
                                      )
                                    );
                                  }}
                                  className="w-48 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                                >
                                  {pdvPaymentMethods.map((m) => (
                                    <option key={m.cod_forma} value={m.cod_forma}>
                                      {m.cod_forma} — {m.nom_forma}
                                    </option>
                                  ))}
                                </select>
                              </td>
                              <td className="px-3 py-2">
                                <CurrencyInput
                                  value={p.amount}
                                  onChangeValue={(v) =>
                                    setPaymentsSummary((prev) =>
                                      prev.map((x) => (x.id === p.id ? { ...x, amount: v } : x))
                                    )
                                  }
                                  prefixStr="R$ "
                                  className="w-36 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-[13px] text-right"
                                />
                              </td>
                              <td className="px-3 py-2">
                                <input
                                  type="number"
                                  min={1}
                                  max={12}
                                  value={p.installments}
                                  onChange={(e) => {
                                    const inst = Math.max(1, Math.min(12, Number(e.target.value) || 1));
                                    setPaymentsSummary((prev) =>
                                      prev.map((x) =>
                                        x.id === p.id
                                          ? { ...x, installments: inst, first_due_days: inst > 1 && x.first_due_days === 0 ? 30 : x.first_due_days }
                                          : x
                                      )
                                    );
                                  }}
                                  className="w-16 px-2 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-[13px] text-center"
                                />
                              </td>
                              <td className="px-3 py-2">
                                <input
                                  type="number"
                                  min={0}
                                  value={p.first_due_days}
                                  onChange={(e) =>
                                    setPaymentsSummary((prev) =>
                                      prev.map((x) => (x.id === p.id ? { ...x, first_due_days: Math.max(0, Number(e.target.value) || 0) } : x))
                                    )
                                  }
                                  className="w-20 px-2 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-[13px] text-center"
                                />
                              </td>
                              <td className="px-3 py-2">
                                <input
                                  type="date"
                                  value={p.base_date}
                                  onChange={(e) =>
                                    setPaymentsSummary((prev) =>
                                      prev.map((x) => (x.id === p.id ? { ...x, base_date: e.target.value } : x))
                                    )
                                  }
                                  className="px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                                />
                              </td>
                              <td className="px-3 py-2 text-center">
                                <button
                                  type="button"
                                  onClick={() => setPaymentsSummary((prev) => prev.filter((x) => x.id !== p.id))}
                                  className="p-1.5 text-slate-400 hover:text-rose-600 cursor-pointer"
                                >
                                  <Trash2 className="w-4 h-4" />
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3 pt-2">
                  <button
                    type="button"
                    onClick={() => setStep(2)}
                    className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 text-sm font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 cursor-pointer"
                  >
                    <ArrowLeft className="w-4 h-4" />
                    Voltar às Divergências
                  </button>

                  <button
                    type="button"
                    disabled={progressActive}
                    onClick={handlePlanCoupons}
                    className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 text-white text-sm font-semibold hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
                  >
                    Gerar Prévia dos Cupons & Rateio
                    <ArrowRight className="w-4 h-4" />
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* ================= ETAPA 4: PRÉVIA & GRAVAÇÃO NO HORUS ================= */}
          {step === 4 && (
            <div className="space-y-5">
              {/* Resultado pós-envio */}
              {commitResult && (
                <div className="rounded-2xl border border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/40 p-5 space-y-4">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5">
                      <FileCheck2 className="w-6 h-6 text-emerald-600" />
                      <div>
                        <h3 className="text-base font-bold text-emerald-900 dark:text-emerald-200">
                          Lote #{commitResult.batch_id} gravado no Horus ({commitResult.sent_ok} cupom(ns) pré-salvo(s))
                        </h3>
                        <p className="text-[13px] text-emerald-800/90 dark:text-emerald-300/90">
                          Abra o PDV do Horus na configuração <strong>{selectedPdv?.nom_pdve}</strong> (Caixa {selectedPdv?.num_caixa}) para finalizar com <strong>F12</strong>.
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setMainTab('history')}
                        className="px-4 py-2 rounded-xl bg-emerald-700 text-white text-[13px] font-semibold hover:bg-emerald-800 cursor-pointer"
                      >
                        Acompanhar Status
                      </button>
                      <button
                        type="button"
                        onClick={resetWizard}
                        className="px-4 py-2 rounded-xl border border-emerald-400 text-emerald-900 dark:text-emerald-200 text-[13px] font-semibold hover:bg-emerald-100 cursor-pointer"
                      >
                        Novo Fechamento
                      </button>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
                    {(commitResult.coupons || []).map((rc: any) => (
                      <div
                        key={rc.coupon_seq}
                        className={`rounded-xl border p-3 bg-white dark:bg-slate-900 ${
                          rc.status === 'SENT' ? 'border-emerald-200' : 'border-rose-300'
                        }`}
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold text-slate-500">Cupom #{rc.coupon_seq}</span>
                          <span className={`px-2 py-0.5 rounded-full text-xs font-bold ${rc.status === 'SENT' ? 'bg-emerald-100 text-emerald-800' : 'bg-rose-100 text-rose-700'}`}>
                            {rc.status === 'SENT' ? `COD_SERIE ${rc.horus_cod_serie}` : 'FALHOU'}
                          </span>
                        </div>
                        <p className="text-sm font-bold text-slate-900 dark:text-white mt-1">{fmtBRL(rc.total_net)}</p>
                        <p className="text-xs text-slate-500 font-mono">Etiqueta: {rc.horus_nf_serie_label}</p>
                        {rc.error_message && <p className="text-xs text-rose-600 mt-1">{rc.error_message}</p>}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Resumo do Lote Planejado */}
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 sm:p-5 space-y-4">
                {/* Barra de Carregamento REAL da Fila de Cupons Individuais */}
                {queueProgress.active && (
                  <div className="rounded-2xl border border-emerald-300 dark:border-emerald-800 bg-emerald-50/90 dark:bg-emerald-950/40 p-4 space-y-2.5 shadow-sm">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-emerald-950 dark:text-emerald-200 text-[13px] font-bold">
                        <Loader2 className="w-4 h-4 animate-spin text-emerald-600 shrink-0" />
                        <span>{queueProgress.currentLabel}</span>
                      </div>
                      <div className="flex items-center gap-3">
                        <span className="text-xs font-mono font-bold text-emerald-800 dark:text-emerald-300">
                          {queueProgress.current}/{queueProgress.total} ({Math.round((queueProgress.current / Math.max(queueProgress.total, 1)) * 100)}%)
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            cancelQueueRef.current = true;
                          }}
                          className="px-2.5 py-1 rounded-lg border border-rose-300 bg-white text-rose-700 text-xs font-bold hover:bg-rose-50 cursor-pointer"
                        >
                          Pausar fila
                        </button>
                      </div>
                    </div>
                    <div className="w-full h-3 rounded-full bg-emerald-200/80 dark:bg-emerald-900/60 overflow-hidden">
                      <div
                        className="h-full bg-emerald-600 rounded-full transition-all duration-300"
                        style={{ width: `${Math.round((queueProgress.current / Math.max(queueProgress.total, 1)) * 100)}%` }}
                      />
                    </div>
                    <div className="flex flex-wrap items-center gap-3 text-xs font-semibold">
                      <span className="text-emerald-800 dark:text-emerald-300">✓ Enviados: {queueProgress.sentOk}</span>
                      {queueProgress.skippedDup > 0 && (
                        <span className="text-amber-700 dark:text-amber-300">⏭ Protegidos (já enviados): {queueProgress.skippedDup}</span>
                      )}
                      {queueProgress.errors > 0 && (
                        <span className="text-rose-700 dark:text-rose-300">✗ Erros: {queueProgress.errors}</span>
                      )}
                    </div>
                  </div>
                )}

                {/* Orientação de Homologação + Sincronização ao Vivo com Horus (Anti-Duplicidade) */}
                <div className="rounded-xl border border-indigo-200 dark:border-indigo-900 bg-indigo-50/70 dark:bg-indigo-950/30 p-3.5 flex flex-col md:flex-row md:items-center justify-between gap-3">
                  <div className="space-y-0.5">
                    <p className="text-[13px] text-indigo-950 dark:text-indigo-200 leading-snug">
                      {isIndividualPosMode ? (
                        <>
                          <strong>Homologação Segura (Cupom Individual):</strong> Envie primeiro <strong>1 cupom para homologar</strong> e confira no PDV do Horus. Cupons que já possuem número no Horus são detectados e <strong>travados automaticamente contra reenvio</strong>.
                        </>
                      ) : (
                        <>
                          <strong>Trava Anti-Duplicidade Horus:</strong> Cupons que já possuam número (<code>COD_SERIE</code>) gravado no Horus são bloqueados automaticamente contra reenvio.
                        </>
                      )}
                    </p>
                    {lastHorusSyncAt && (
                      <p className="text-xs text-indigo-800/80 dark:text-indigo-300/80">
                        Sincronizado ao vivo com Horus e PDV B2B às {fmtTimeBR(lastHorusSyncAt)}.
                      </p>
                    )}
                  </div>
                  <div className="flex items-center gap-2 flex-wrap shrink-0">
                    <span className="px-2.5 py-1.5 rounded-lg bg-white dark:bg-slate-900 border border-indigo-200 dark:border-indigo-800 text-xs font-bold text-indigo-800 dark:text-indigo-300 whitespace-nowrap">
                      Enviados / Travados: {sentCouponsCount} / {plannedCoupons.length}
                    </span>
                    <button
                      type="button"
                      disabled={syncingCouponsStatus || committing}
                      onClick={() => syncPlannedCouponsWithHorus(plannedCoupons, selectedPdv, false)}
                      title="Consultar ao vivo no Horus (NF_SERIE) e travar qualquer cupom que já possua número gerado"
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-indigo-300 dark:border-indigo-700 bg-white dark:bg-slate-900 text-indigo-700 dark:text-indigo-300 text-xs font-bold hover:bg-indigo-100/70 disabled:opacity-50 cursor-pointer"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${syncingCouponsStatus ? 'animate-spin' : ''}`} />
                      {syncingCouponsStatus ? 'Sincronizando...' : 'Sincronizar Horus'}
                    </button>
                  </div>
                </div>

                {/* De/Para de Formas de Pagamento (PDV B2B -> Horus) direto na Etapa 4 */}
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40 p-4 space-y-3">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <div className="flex items-center gap-2 flex-wrap">
                      <CreditCard className="w-4 h-4 text-emerald-600 shrink-0" />
                      <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                        De/Para de Formas de Pagamento ({sourceType === 'CRONUZ_POS' ? 'PDV B2B' : 'Evento'} → Horus)
                      </h3>
                      <span className="text-xs text-slate-500">
                        Altera instantaneamente todos os cupons pendentes (não afeta cupons já enviados)
                      </span>
                    </div>
                    <button
                      type="button"
                      disabled={savingPaymentMapping}
                      onClick={handleSavePaymentMappingDefault}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-emerald-400 bg-white dark:bg-slate-900 text-emerald-700 dark:text-emerald-300 text-xs font-bold hover:bg-emerald-50 disabled:opacity-50 self-start sm:self-auto shrink-0 cursor-pointer"
                    >
                      {savingPaymentMapping ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                      Salvar De/Para padrão
                    </button>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                    {activeCanonicalPaymentKeys.map((canon) => (
                      <div key={canon}>
                        <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                          {canon} ({sourceType === 'CRONUZ_POS' ? 'PDV B2B' : 'Origem'}) → Horus
                        </label>
                        <select
                          value={paymentMethodMap[canon] || ''}
                          disabled={committing || pendingCoupons.length === 0}
                          onChange={(e) => handleChangePaymentDePara(canon, Number(e.target.value))}
                          className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] disabled:opacity-60"
                        >
                          {pdvPaymentMethods.map((m) => (
                            <option key={m.cod_forma} value={m.cod_forma}>
                              {m.cod_forma} — {m.nom_forma}
                            </option>
                          ))}
                        </select>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3 pb-3 border-b border-slate-100 dark:border-slate-800">
                  <div>
                    <h2 className="text-base font-bold text-slate-900 dark:text-white">
                      Prévia Final — {plannedCoupons.length} Cupom(ns) para Pré-Salvamento no Horus
                    </h2>
                    <p className="text-[13px] text-slate-600 dark:text-slate-400">
                      PDV: <strong>{selectedPdv?.nom_pdve}</strong> (Caixa {selectedPdv?.num_caixa} • Local {selectedPdv?.cod_local}) • Cliente:{' '}
                      <strong>{selectedCustomer?.cod_cli} — {selectedCustomer?.nom_cli}</strong>
                    </p>
                  </div>

                  {isIndividualPosMode ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        disabled={committing || sendingSingleSeq !== null || pendingCoupons.length === 0}
                        onClick={() => {
                          const firstTarget = selectedPendingCoupons[0] || pendingCoupons[0];
                          if (firstTarget) handleSendSingleCouponForApproval(firstTarget);
                        }}
                        className="inline-flex items-center gap-1.5 px-3.5 py-2.5 rounded-xl border border-amber-400 bg-amber-50 text-amber-900 text-[13px] font-semibold hover:bg-amber-100 disabled:opacity-50 cursor-pointer"
                      >
                        {sendingSingleSeq !== null ? (
                          <Loader2 className="w-4 h-4 animate-spin" />
                        ) : (
                          <FlaskConical className="w-4 h-4" />
                        )}
                        Enviar 1 Cupom (Homologar)
                      </button>
                      <button
                        type="button"
                        disabled={committing || sendingSingleSeq !== null || selectedPendingCoupons.length === 0}
                        onClick={handleSendSelectedCouponsQueue}
                        className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 text-white text-sm font-semibold hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
                      >
                        {committing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
                        Enviar {selectedPendingCoupons.length} Selecionado(s)
                      </button>
                    </div>
                  ) : (
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        disabled={committing || progressActive}
                        onClick={() => handleCommitToHorus(true)}
                        className="inline-flex items-center gap-1.5 px-3.5 py-2.5 rounded-xl border border-amber-400 bg-amber-50 text-amber-900 text-[13px] font-semibold hover:bg-amber-100 disabled:opacity-50 cursor-pointer"
                      >
                        <FlaskConical className="w-4 h-4" />
                        Enviar 1º Cupom (Teste no PDV)
                      </button>
                      <button
                        type="button"
                        disabled={committing || progressActive}
                        onClick={() => handleCommitToHorus(false)}
                        className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 text-white text-sm font-semibold hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
                      >
                        <Send className="w-4 h-4" />
                        Pré-Salvar {plannedCoupons.length} Cupom(ns) no Horus
                      </button>
                    </div>
                  )}
                </div>

                {/* Barra de Seleção em Lote (Modo Individual) */}
                {isIndividualPosMode && (
                  <div className="flex flex-wrap items-center justify-between gap-2 px-1">
                    <label className="inline-flex items-center gap-2 text-[13px] font-semibold text-slate-700 dark:text-slate-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={
                          pendingCoupons.length > 0 &&
                          pendingCoupons.every((c) => selectedCouponSeqs.includes(c.coupon_seq))
                        }
                        disabled={pendingCoupons.length === 0 || committing}
                        onChange={toggleSelectAllPending}
                        className="w-4 h-4 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
                      />
                      Selecionar todos os pendentes ({pendingCoupons.length})
                    </label>
                    <p className="text-xs text-slate-500">
                      Selecionados: <strong>{selectedPendingCoupons.length}</strong> ({fmtBRL(selectedPendingCoupons.reduce((a, b) => a + b.total_net, 0))}) • Já enviados: <strong>{sentCouponsCount}</strong>
                    </p>
                  </div>
                )}

                {/* Lista de Cupons Planejados (expansível + pagamentos editáveis) */}
                <div className="space-y-3">
                  {plannedCoupons.map((c) => {
                    const isOpen = expandedCouponSeq === c.coupon_seq;
                    const diff = Number((c.total_net - c.payments_total).toFixed(2));
                    const isBalanced = Math.abs(diff) <= 0.01;
                    const sendInfo = couponSendState[c.coupon_seq];
                    const alreadySent = isCouponAlreadySent(c.coupon_seq);
                    const isChecked = !alreadySent && selectedCouponSeqs.includes(c.coupon_seq);
                    return (
                      <div
                        key={c.coupon_seq}
                        className={`rounded-2xl border overflow-hidden ${
                          alreadySent
                            ? 'border-emerald-300 dark:border-emerald-800 bg-emerald-50/20'
                            : sendInfo?.status === 'FAILED'
                            ? 'border-rose-300 dark:border-rose-800'
                            : 'border-slate-200 dark:border-slate-800'
                        }`}
                      >
                        <div className="w-full px-4 py-3 bg-slate-50/70 dark:bg-slate-800/40 flex flex-wrap items-center justify-between gap-3">
                          <div className="flex items-center gap-3 flex-wrap">
                            {isIndividualPosMode && (
                              <input
                                type="checkbox"
                                checked={isChecked}
                                disabled={alreadySent || committing}
                                onChange={() => toggleSelectCoupon(c.coupon_seq)}
                                title={alreadySent ? 'Já enviado — protegido contra duplicidade' : 'Selecionar para envio'}
                                className="w-4 h-4 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500 disabled:opacity-40 cursor-pointer"
                              />
                            )}
                            <button
                              type="button"
                              onClick={() => setExpandedCouponSeq(isOpen ? null : c.coupon_seq)}
                              className="flex items-center gap-3 flex-wrap text-left cursor-pointer"
                            >
                              <span className="px-2.5 py-1 rounded-lg bg-slate-900 dark:bg-white text-white dark:text-slate-900 text-xs font-bold">
                                Cupom #{c.coupon_seq}
                              </span>
                              <span className="text-[13px] font-semibold text-slate-800 dark:text-slate-200">
                                {c.source_coupon_ref || `Lote ${c.coupon_seq}`} • {c.items_count} item(ns) ({c.total_qty} un.)
                              </span>
                              <span className="inline-flex items-center gap-1 text-xs text-slate-500">
                                <Calendar className="w-3.5 h-3.5" /> Venda: {fmtDateBR(c.sale_date)}
                              </span>
                            </button>
                          </div>
                          <div className="flex items-center gap-2.5 flex-wrap">
                            <span className="text-sm font-bold text-slate-900 dark:text-white font-mono">
                              {fmtBRL(c.total_net)}
                            </span>
                            {alreadySent ? (
                              <span
                                title="Este cupom já possui registro no Horus e está bloqueado contra reenvio."
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                              >
                                <Lock className="w-3.5 h-3.5" />
                                Já no Horus
                                {sendInfo?.horus_cod_serie ? ` • COD_SERIE ${sendInfo.horus_cod_serie}` : ''}
                                {sendInfo?.nro_coo ? ` • NFC-e ${sendInfo.nro_coo}` : ''}
                              </span>
                            ) : sendInfo?.status === 'FAILED' ? (
                              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-bold bg-rose-100 text-rose-700" title={sendInfo.error_message || ''}>
                                <XCircle className="w-3.5 h-3.5" />
                                Falhou (pode reenviar)
                              </span>
                            ) : (
                              <span
                                className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                                  isBalanced
                                    ? 'bg-emerald-100 text-emerald-700'
                                    : 'bg-rose-100 text-rose-700'
                                }`}
                              >
                                {isBalanced ? 'Financeiro Batido' : `Dif: ${fmtBRL(diff)}`}
                              </span>
                            )}
                            {isIndividualPosMode && !alreadySent && (
                              <button
                                type="button"
                                disabled={committing || sendingSingleSeq !== null}
                                onClick={() => handleSendSingleCouponForApproval(c)}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-emerald-500 bg-white dark:bg-slate-900 text-emerald-700 dark:text-emerald-300 text-xs font-bold hover:bg-emerald-50 disabled:opacity-50 cursor-pointer"
                              >
                                {sendingSingleSeq === c.coupon_seq ? (
                                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                ) : (
                                  <Send className="w-3.5 h-3.5" />
                                )}
                                Enviar este
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => setExpandedCouponSeq(isOpen ? null : c.coupon_seq)}
                              className="p-1 text-slate-500 hover:text-slate-800 cursor-pointer"
                            >
                              {isOpen ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                            </button>
                          </div>
                        </div>

                        {isOpen && (
                          <div className="p-4 space-y-4 bg-white dark:bg-slate-900">
                            {/* Financeiro Editável do Cupom */}
                            <div className="space-y-2">
                              <div className="flex items-center justify-between">
                                <h4 className="text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-400">
                                  Lançamentos Financeiros (NF_SERIE_LANCTOS)
                                </h4>
                                <button
                                  type="button"
                                  onClick={() => addCouponPaymentLine(c.coupon_seq)}
                                  className="text-xs font-bold text-emerald-700 hover:underline inline-flex items-center gap-1 cursor-pointer"
                                >
                                  <Plus className="w-3.5 h-3.5" /> Adicionar lançamento
                                </button>
                              </div>
                              <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
                                <table className="w-full text-left border-collapse">
                                  <thead className="bg-slate-50 dark:bg-slate-800/70">
                                    <tr>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">#</th>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">Forma Horus</th>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">Parcela</th>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">Vencimento (DAT_VENCIMENTO)</th>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Valor</th>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300 text-center">Ação</th>
                                    </tr>
                                  </thead>
                                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                                    {c.payments.map((p, pIdx) => (
                                      <tr key={pIdx}>
                                        <td className="px-3 py-1.5 text-xs font-mono text-slate-500">{pIdx + 1}</td>
                                        <td className="px-3 py-1.5">
                                          <select
                                            value={p.cod_forma}
                                            onChange={(e) => updateCouponPayment(c.coupon_seq, pIdx, 'cod_forma', Number(e.target.value))}
                                            className="px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                                          >
                                            {pdvPaymentMethods.map((m) => (
                                              <option key={m.cod_forma} value={m.cod_forma}>
                                                {m.cod_forma} — {m.nom_forma}
                                              </option>
                                            ))}
                                          </select>
                                        </td>
                                        <td className="px-3 py-1.5 text-xs text-slate-600 font-mono">
                                          {p.installment}/{p.installments_total}
                                        </td>
                                        <td className="px-3 py-1.5">
                                          <input
                                            type="date"
                                            value={p.due_date}
                                            onChange={(e) => updateCouponPayment(c.coupon_seq, pIdx, 'due_date', e.target.value)}
                                            className="px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                                          />
                                        </td>
                                        <td className="px-3 py-1.5 text-right">
                                          <CurrencyInput
                                            value={p.amount}
                                            onChangeValue={(v) => updateCouponPayment(c.coupon_seq, pIdx, 'amount', v)}
                                            prefixStr="R$ "
                                            className="w-32 px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-[13px] text-right"
                                          />
                                        </td>
                                        <td className="px-3 py-1.5 text-center">
                                          <button
                                            type="button"
                                            onClick={() => removeCouponPaymentLine(c.coupon_seq, pIdx)}
                                            className="p-1 text-slate-400 hover:text-rose-600 cursor-pointer"
                                          >
                                            <Trash2 className="w-3.5 h-3.5" />
                                          </button>
                                        </td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>
                            </div>

                            {/* Itens do Cupom */}
                            <div className="space-y-2">
                              <h4 className="text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-400">
                                Itens do Cupom (NF_SERIE_ITENS)
                              </h4>
                              <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 max-h-64">
                                <table className="w-full text-left border-collapse">
                                  <thead className="bg-slate-50 dark:bg-slate-800/70 sticky top-0">
                                    <tr>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">ISBN</th>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">Item</th>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Qtd</th>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Bruto Unit.</th>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Líq. Unit. (4c)</th>
                                      <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Total Líq.</th>
                                    </tr>
                                  </thead>
                                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                                    {c.items.map((it, idx) => (
                                      <tr key={idx}>
                                        <td className="px-3 py-1.5 font-mono text-[13px] text-slate-700 dark:text-slate-300">{it.isbn}</td>
                                        <td className="px-3 py-1.5 text-[13px] text-slate-900 dark:text-white max-w-[300px] truncate">{it.description}</td>
                                        <td className="px-3 py-1.5 text-right font-mono text-[13px]">{it.quantity}</td>
                                        <td className="px-3 py-1.5 text-right font-mono text-[13px] text-slate-500">{fmtBRL(it.vlr_bruto_item)}</td>
                                        <td className="px-3 py-1.5 text-right font-mono text-[13px]">R$ {it.vlr_liquido_item.toFixed(4)}</td>
                                        <td className="px-3 py-1.5 text-right font-mono text-[13px] font-bold">{fmtBRL(it.vlr_total_liquido)}</td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>

                <div className="flex justify-start pt-2">
                  <button
                    type="button"
                    onClick={() => setStep(3)}
                    className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 text-sm font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 cursor-pointer"
                  >
                    <ArrowLeft className="w-4 h-4" />
                    Voltar ao Rateio e PDV
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      ) : (
        /* ================= ABA HISTÓRICO & STATUS AO VIVO NO HORUS ================= */
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 sm:p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                Histórico de Fechamentos & Status ao Vivo no Horus
              </h2>
              <p className="text-xs text-slate-500">
                Consulta em tempo real na tabela NF_SERIE do Horus para acompanhar a finalização (F12) no PDV.
              </p>
            </div>
            <button
              type="button"
              onClick={loadBatches}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-[13px] font-semibold hover:bg-slate-200 cursor-pointer"
            >
              <RefreshCw className={`w-4 h-4 ${loadingBatches ? 'animate-spin' : ''}`} />
              Atualizar Status
            </button>
          </div>

          {loadingBatches ? (
            <div className="py-10 text-center text-sm text-slate-500">Consultando status ao vivo no Horus...</div>
          ) : batches.length === 0 ? (
            <div className="py-10 text-center text-sm text-slate-500">Nenhum fechamento de evento enviado ainda.</div>
          ) : (
            <div className="space-y-3">
              {batches.map((b) => {
                const open = expandedBatchId === b.id;
                const isRemovingThisBatch = removingBatchId === b.id;
                const isRemovedBatch = b.status === 'REMOVED';
                return (
                  <div
                    key={b.id}
                    className={`rounded-2xl border overflow-hidden ${
                      isRemovedBatch
                        ? 'border-slate-200/80 dark:border-slate-800 opacity-80'
                        : 'border-slate-200 dark:border-slate-800'
                    }`}
                  >
                    <div className="w-full px-4 py-3.5 bg-slate-50/70 dark:bg-slate-800/40 flex flex-wrap items-center justify-between gap-3">
                      <button
                        type="button"
                        onClick={() => setExpandedBatchId(open ? null : b.id)}
                        className="text-left flex-1 min-w-[240px] cursor-pointer"
                      >
                        <div className="flex items-center gap-2 flex-wrap">
                          <p className="text-sm font-bold text-slate-900 dark:text-white">
                            Lote #{b.id} — {b.title}
                          </p>
                          {isRemovedBatch && (
                            <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200">
                              Removido do PDV
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-slate-500 mt-0.5">
                          {b.nom_pdve} (Caixa {b.nro_caixa}) • Cliente: {b.cod_cli} - {b.nom_cli} • {fmtDateBR(b.created_at)}
                        </p>
                      </button>
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-sm font-bold font-mono text-slate-900 dark:text-white">
                          {fmtBRL(b.total_net_amount)}
                        </span>
                        {!isRemovedBatch && (
                          <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-amber-100 text-amber-800">
                            Aguardando PDV: {b.pending_count}
                          </span>
                        )}
                        <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800">
                          Emitidos: {b.finalized_count}
                        </span>
                        {b.cancelled_count > 0 && (
                          <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-rose-100 text-rose-700">
                            Cancelados: {b.cancelled_count}
                          </span>
                        )}
                        {b.removed_count > 0 && (
                          <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200">
                            Removidos: {b.removed_count}
                          </span>
                        )}
                        {b.can_remove_batch ? (
                          <button
                            type="button"
                            disabled={isRemovingThisBatch || removingCouponId !== null}
                            onClick={() => handleRemoveBatchFromPdv(b)}
                            title="Remover todos os cupons pré-salvos deste lote do PDV Horus (permitido apenas sem nota fiscal vinculada)"
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-rose-300 dark:border-rose-800 bg-white dark:bg-slate-900 text-rose-700 dark:text-rose-300 text-xs font-bold hover:bg-rose-50 dark:hover:bg-rose-950/40 disabled:opacity-50 cursor-pointer"
                          >
                            {isRemovingThisBatch ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Trash2 className="w-3.5 h-3.5" />
                            )}
                            Remover do PDV
                          </button>
                        ) : b.finalized_count > 0 ? (
                          <span
                            title="Lote protegido: já possui NFC-e emitida no Horus e não pode ser removido."
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-500"
                          >
                            <Lock className="w-3 h-3" />
                            Protegido
                          </span>
                        ) : null}
                        <button
                          type="button"
                          onClick={() => setExpandedBatchId(open ? null : b.id)}
                          className="p-1 text-slate-500 hover:text-slate-800 cursor-pointer"
                          aria-label={open ? 'Recolher lote' : 'Expandir lote'}
                        >
                          {open ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                        </button>
                      </div>
                    </div>

                    {open && (
                      <div className="p-4 overflow-x-auto bg-white dark:bg-slate-900">
                        <table className="w-full text-left border-collapse">
                          <thead className="bg-slate-50 dark:bg-slate-800">
                            <tr>
                              <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">Seq</th>
                              <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">COD_SERIE Horus</th>
                              <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">Etiqueta</th>
                              <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Itens/Qtd</th>
                              <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300 text-right">Valor Líq.</th>
                              <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">Status ao Vivo (Horus)</th>
                              <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300">NFC-e / COO</th>
                              <th className="px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300 text-center">Ação</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                            {(b.coupons || []).map((cp: any) => (
                              <tr key={cp.id} className={cp.live_state === 'REMOVED' ? 'opacity-60' : ''}>
                                <td className="px-3 py-2 text-[13px] font-mono">#{cp.coupon_seq}</td>
                                <td className="px-3 py-2 text-[13px] font-mono font-bold">{cp.horus_cod_serie || '—'}</td>
                                <td className="px-3 py-2 text-[13px] font-mono text-slate-600">{cp.horus_nf_serie_label}</td>
                                <td className="px-3 py-2 text-[13px] text-right font-mono">{cp.items_count} / {cp.total_qty} un.</td>
                                <td className="px-3 py-2 text-[13px] text-right font-mono font-bold">{fmtBRL(cp.total_net)}</td>
                                <td className="px-3 py-2">
                                  {cp.live_state === 'FINALIZED' ? (
                                    <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800">
                                      NFC-e Emitida (PDVFIM)
                                    </span>
                                  ) : cp.live_state === 'PENDING_PDV' ? (
                                    <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-amber-100 text-amber-800">
                                      Pré-Salvo no PDV (PDVNOV)
                                    </span>
                                  ) : cp.live_state === 'CANCELLED' ? (
                                    <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-rose-100 text-rose-700">
                                      Cancelado no Horus
                                    </span>
                                  ) : cp.live_state === 'REMOVED' ? (
                                    <span
                                      title={cp.error_message || 'Removido do PDV Horus'}
                                      className="px-2 py-0.5 rounded-full text-xs font-bold bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200"
                                    >
                                      Removido do PDV
                                    </span>
                                  ) : (
                                    <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-slate-100 text-slate-700">
                                      {cp.live_state}
                                    </span>
                                  )}
                                </td>
                                <td className="px-3 py-2 text-[13px] font-mono text-slate-600">
                                  {cp.horus_live?.nro_coo ? `COO ${cp.horus_live.nro_coo} (${cp.horus_live.nf_serie})` : '—'}
                                </td>
                                <td className="px-3 py-2 text-center">
                                  {cp.can_remove ? (
                                    <button
                                      type="button"
                                      disabled={removingCouponId === cp.id || isRemovingThisBatch}
                                      onClick={() => handleRemoveCouponFromPdv(b, cp)}
                                      title="Remover este cupom pré-salvo do PDV Horus (sem nota fiscal emitida)"
                                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-rose-300 dark:border-rose-800 text-rose-700 dark:text-rose-300 text-xs font-bold hover:bg-rose-50 dark:hover:bg-rose-950/40 disabled:opacity-50 cursor-pointer"
                                    >
                                      {removingCouponId === cp.id ? (
                                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                      ) : (
                                        <Trash2 className="w-3.5 h-3.5" />
                                      )}
                                      Remover
                                    </button>
                                  ) : cp.live_state === 'FINALIZED' ? (
                                    <span
                                      title={cp.remove_block_reason || 'Cupom com nota fiscal emitida — remoção bloqueada.'}
                                      className="inline-flex items-center gap-1 text-xs font-semibold text-slate-400"
                                    >
                                      <Lock className="w-3.5 h-3.5" />
                                      NF vinculada
                                    </span>
                                  ) : cp.live_state === 'REMOVED' ? (
                                    <span className="text-xs text-slate-400" title={cp.error_message || ''}>
                                      Estornado
                                    </span>
                                  ) : (
                                    <span className="text-xs text-slate-400">—</span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Modal: Cadastro Rápido de Cliente sem CPF (Modelo COD_CLI = 1) */}
      {showQuickCustomerModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4 shadow-2xl">
            <div>
              <h3 className="text-base font-bold text-slate-900 dark:text-white">
                Novo Cliente de Evento no Horus
              </h3>
              <p className="text-xs text-slate-500 mt-1">
                Cadastra diretamente na tabela CLIENTES usando o modelo do Cód. 1 (CONSUMIDORES DIVERSOS — sem obrigatoriedade de CPF ou endereço).
              </p>
            </div>

            <div className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  Nome do Cliente *
                </label>
                <input
                  type="text"
                  value={quickCliName}
                  onChange={(e) => setQuickCliName(e.target.value)}
                  placeholder="Ex: CONSUMIDOR FEIRA DO LIVRO SP"
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  CPF (Opcional — pode deixar em branco)
                </label>
                <input
                  type="text"
                  value={quickCliCpf}
                  onChange={(e) => setQuickCliCpf(e.target.value)}
                  placeholder="Opcional"
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  E-mail (Opcional)
                </label>
                <input
                  type="email"
                  value={quickCliEmail}
                  onChange={(e) => setQuickCliEmail(e.target.value)}
                  placeholder="Opcional"
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px]"
                />
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowQuickCustomerModal(false)}
                className="px-4 py-2 rounded-xl border border-slate-200 dark:border-slate-700 text-[13px] font-semibold cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={creatingQuickCli}
                onClick={handleQuickCreateCustomer}
                className="px-4 py-2 rounded-xl bg-emerald-600 text-white text-[13px] font-semibold hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
              >
                {creatingQuickCli ? 'Cadastrando...' : 'Cadastrar no Horus'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
