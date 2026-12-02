'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  BookmarkCheck,
  Building2,
  Check,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  Columns3,
  DatabaseZap,
  Download,
  FileSpreadsheet,
  Filter,
  Info,
  Layers,
  Loader2,
  Play,
  Plus,
  RotateCcw,
  Save,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken, getUser } from '@/lib/auth';
import { CurrencyInput } from '@/components/CurrencyInput';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

// ── Tipos ────────────────────────────────────────────────────────────────────
type GroupModeId = 'NONE' | 'ITEM' | 'EDITORA' | 'FILIAL';
type FieldType = 'text' | 'code' | 'integer' | 'currency' | 'percent';
type FilterOperator = 'contains' | 'eq' | 'neq' | 'gt' | 'gte' | 'lt' | 'lte';

interface FieldMeta {
  key: string;
  label: string;
  group: string;
  type: FieldType;
  align: 'left' | 'right' | 'center';
  filterable: boolean;
  sortable: boolean;
  default_visible: boolean;
  modes: GroupModeId[];
}

interface BranchOption {
  id: number;
  nome: string;
  cnpj: string;
  cod_empresa: number;
  cod_filial: number;
  locais: number[];
  label: string;
}

interface ReportFilter {
  field: string;
  operator: FilterOperator;
  value: string | number;
}

interface ReportSpec {
  dataset_id: 'estoque_produtos';
  group_by: GroupModeId;
  branch_ids: number[];
  columns: string[];
  filters: ReportFilter[];
  sort_by: string;
  sort_dir: 'ASC' | 'DESC';
  limit: number;
}

interface SystemPreset {
  code: string;
  name: string;
  description: string;
  spec: ReportSpec;
}

interface SavedTemplate {
  id: number;
  name: string;
  description: string;
  dataset_id: string;
  spec: ReportSpec;
  is_shared: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

interface QuotaStatus {
  gemini_configured: boolean;
  model: string;
  global_used: number;
  global_limit: number;
  seller_used: number;
  seller_limit: number;
  usage_pct: number;
  warning_80: boolean;
  blocked: boolean;
  status_message: string | null;
  resets_at: string;
}

interface GuidedOption {
  id: string;
  label: string;
  badge?: string;
  step: 'branches' | 'stock_scope' | 'grouping' | 'publisher_scope';
  value: any;
}

interface GuidedQuestion {
  step: 'branches' | 'stock_scope' | 'grouping' | 'publisher_scope';
  question: string;
  helper?: string;
  allow_text_input?: boolean;
  text_placeholder?: string;
  options: GuidedOption[];
}

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  provider?: string;
  notice?: string | null;
}

interface ExecutionResult {
  spec: ReportSpec;
  columns: FieldMeta[];
  rows: Record<string, any>[];
  page: number;
  page_size: number;
  total_rows: number;
  total_pages: number;
  summary: {
    total_rows: number;
    total_skus: number;
    total_units_available: number;
    total_units_physical: number;
    total_value_cost: number;
    total_value_cover: number;
  };
  applied_rule: {
    duration_ms: number;
    executed_at_brt: string;
    tables_used: string[];
    branches_used: string[];
    uses_local_stock: boolean;
    pagination_mode: string;
    sql_preview?: string | null;
  };
}

const DEFAULT_SPEC: ReportSpec = {
  dataset_id: 'estoque_produtos',
  group_by: 'NONE',
  branch_ids: [],
  columns: [
    'isbn',
    'titulo',
    'editora',
    'filial_nome',
    'saldo_disponivel',
    'preco_capa',
    'custo_medio',
    'valor_estoque_custo',
  ],
  filters: [{ field: 'saldo_disponivel', operator: 'gt', value: 0 }],
  sort_by: 'saldo_disponivel',
  sort_dir: 'DESC',
  limit: 100,
};

const QUICK_PROMPTS = [
  'Quero relatório de estoque com ISBN, título, preço de capa e custo médio',
  'Resumo de valorização do estoque agrupado por editora com saldo > 0',
  'Comparativo de estoque e custo entre todas as filiais',
  'Listar itens zerados no estoque com ISBN, título e editora',
];

function formatMoney(v: number): string {
  return (Number(v) || 0).toLocaleString('pt-BR', {
    style: 'currency',
    currency: 'BRL',
  });
}

function formatInt(v: number): string {
  return Math.round(Number(v) || 0).toLocaleString('pt-BR');
}

function formatPercent(v: number): string {
  return `${(Number(v) || 0).toLocaleString('pt-BR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}%`;
}

function formatCellValue(val: any, type: FieldType): string {
  if (val === null || val === undefined || val === '') return '—';
  if (type === 'currency') return formatMoney(Number(val));
  if (type === 'integer') return formatInt(Number(val));
  if (type === 'percent') return formatPercent(Number(val));
  return String(val);
}

export default function HorusRelatoriosDinamicosPage() {
  // ── Estado Geral & Bootstrap ───────────────────────────────────────────────
  const [loadingBootstrap, setLoadingBootstrap] = useState(true);
  const [bootstrapError, setBootstrapError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<1 | 2 | 3 | 4>(1);

  const [isMaster, setIsMaster] = useState(false);
  const [horusSqlEnabled, setHorusSqlEnabled] = useState(false);
  const [branches, setBranches] = useState<BranchOption[]>([]);
  const [fields, setFields] = useState<FieldMeta[]>([]);
  const [groupModes, setGroupModes] = useState<{ id: GroupModeId; label: string; description: string }[]>([]);
  const [operators, setOperators] = useState<{ id: FilterOperator; label: string; types: FieldType[] }[]>([]);
  const [defaultColsByGroup, setDefaultColsByGroup] = useState<Record<string, string[]>>({});
  const [systemPresets, setSystemPresets] = useState<SystemPreset[]>([]);
  const [templates, setTemplates] = useState<SavedTemplate[]>([]);
  const [quota, setQuota] = useState<QuotaStatus | null>(null);
  const [roadmapNote, setRoadmapNote] = useState('');

  // ── Estado do Relatório Atual (ReportSpec) ─────────────────────────────────
  const [spec, setSpec] = useState<ReportSpec>(DEFAULT_SPEC);
  const [activeTemplateId, setActiveTemplateId] = useState<number | null>(null);
  const [activeTemplateName, setActiveTemplateName] = useState<string>('Novo Relatório');

  // ── Estado do Assistente Guiado (IA + Local) ───────────────────────────────
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([
    {
      id: 'welcome',
      role: 'assistant',
      text: 'Olá! Descreva o relatório de estoque do Horus que você precisa (ex.: "quero estoque com ISBN, preço de capa e custo") ou escolha uma opção abaixo. Vou conduzir perguntas rápidas para montar tudo sem erro.',
      provider: 'LOCAL_GUIDED',
    },
  ]);
  const [promptInput, setPromptInput] = useState('');
  const [publisherStepInput, setPublisherStepInput] = useState('');
  const [answeredSteps, setAnsweredSteps] = useState<string[]>([]);
  const [nextQuestion, setNextQuestion] = useState<GuidedQuestion | null>(null);
  const [readyToRun, setReadyToRun] = useState(false);
  const [assistantLoading, setAssistantLoading] = useState(false);

  // ── Estado do Editor Manual (Etapa 2) ──────────────────────────────────────
  const [fieldSearch, setFieldSearch] = useState('');
  const [publisherSuggestions, setPublisherSuggestions] = useState<{ cod_editora: number; nome: string }[]>([]);
  const [loadingPublishers, setLoadingPublishers] = useState(false);

  // ── Estado de Execução & Planilha Excel (Etapa 3) ──────────────────────────
  const [executing, setExecuting] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [result, setResult] = useState<ExecutionResult | null>(null);
  const [executeError, setExecuteError] = useState<string | null>(null);
  const [selectedRowIndex, setSelectedRowIndex] = useState<number>(0);

  // ── Modais ─────────────────────────────────────────────────────────────────
  const [showSaveModal, setShowSaveModal] = useState(false);
  const [saveName, setSaveName] = useState('');
  const [saveDesc, setSaveDesc] = useState('');
  const [saveShared, setSaveShared] = useState(true);
  const [savingTemplate, setSavingTemplate] = useState(false);
  const [showRuleModal, setShowRuleModal] = useState(false);

  const chatEndRef = useRef<HTMLDivElement | null>(null);

  const fieldMap = useMemo(() => {
    const m: Record<string, FieldMeta> = {};
    for (const f of fields) m[f.key] = f;
    return m;
  }, [fields]);

  const allowedFieldsForMode = useMemo(
    () => fields.filter((f) => f.modes.includes(spec.group_by)),
    [fields, spec.group_by]
  );

  // ── Bootstrap Inicial ──────────────────────────────────────────────────────
  const loadBootstrap = useCallback(async () => {
    setLoadingBootstrap(true);
    setBootstrapError(null);
    const token = getToken();
    const user = getUser();
    if (!token) {
      setBootstrapError('Sessão expirada. Faça login novamente.');
      setLoadingBootstrap(false);
      return;
    }
    try {
      const qs = user?.company_id ? `?company_id=${user.company_id}` : '';
      const res = await fetch(`${API}/horus-direct/reports/bootstrap${qs}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setBootstrapError(err?.detail || `Erro ao carregar módulo (HTTP ${res.status}).`);
        return;
      }
      const data = await res.json();
      setIsMaster(Boolean(data.is_master));
      setHorusSqlEnabled(Boolean(data.horus_sql_enabled));
      setBranches(data.branches || []);
      setFields(data.catalog?.fields || []);
      setGroupModes(data.catalog?.group_modes || []);
      setOperators(data.catalog?.operators || []);
      setDefaultColsByGroup(data.catalog?.default_columns_by_group || {});
      setSystemPresets(data.catalog?.system_presets || []);
      setTemplates(data.templates || []);
      setQuota(data.quota || null);
      setRoadmapNote(data.roadmap_note || '');

      // Carrega a 1ª pergunta guiada sem gastar tokens
      const initRes = await fetch(`${API}/horus-direct/reports/assistant`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          message: '',
          current_spec: DEFAULT_SPEC,
          answered_steps: [],
        }),
      });
      if (initRes.ok) {
        const initData = await initRes.json();
        setNextQuestion(initData.next_question || null);
        setReadyToRun(Boolean(initData.ready_to_run));
      }
    } catch (err: any) {
      setBootstrapError(`Erro de comunicação com o servidor: ${err?.message || err}`);
    } finally {
      setLoadingBootstrap(false);
    }
  }, []);

  useEffect(() => {
    loadBootstrap();
  }, [loadBootstrap]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [chatMessages, nextQuestion]);

  // ── Execução do Relatório contra Horus SQL ─────────────────────────────────
  const executeReport = useCallback(
    async (targetSpec: ReportSpec = spec, page = 1, pageSize = targetSpec.limit || 100) => {
      const token = getToken();
      if (!token) return;
      setExecuting(true);
      setExecuteError(null);
      try {
        const res = await fetch(`${API}/horus-direct/reports/execute`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify({
            spec: targetSpec,
            page,
            page_size: pageSize,
            template_id: activeTemplateId,
          }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          const detail = err?.detail || `Erro ao executar relatório (HTTP ${res.status}).`;
          setExecuteError(detail);
          toast.error(detail);
          setActiveTab(3);
          return;
        }
        const data: ExecutionResult = await res.json();
        setResult(data);
        setSpec(data.spec);
        setSelectedRowIndex(0);
        setActiveTab(3);
        toast.success(`Relatório carregado: ${formatInt(data.total_rows)} registro(s) em ${(data.applied_rule.duration_ms / 1000).toFixed(2)}s.`);
      } catch (err: any) {
        const msg = `Erro de rede ao consultar o Horus: ${err?.message || err}`;
        setExecuteError(msg);
        toast.error(msg);
      } finally {
        setExecuting(false);
      }
    },
    [spec, activeTemplateId]
  );

  // ── Exportação Excel Streaming ─────────────────────────────────────────────
  const handleExportExcel = useCallback(async () => {
    const token = getToken();
    if (!token) return;
    setExporting(true);
    try {
      const res = await fetch(`${API}/horus-direct/reports/export-xlsx`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          spec,
          page: 1,
          page_size: 100,
          template_id: activeTemplateId,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast.error(err?.detail || 'Erro ao gerar planilha Excel.');
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `relatorio_horus_estoque.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success('Planilha Excel (.xlsx) exportada com sucesso!');
    } catch (err: any) {
      toast.error(`Erro ao exportar Excel: ${err?.message || err}`);
    } finally {
      setExporting(false);
    }
  }, [spec, activeTemplateId]);

  // ── Atalhos de Teclado Padrão Cronuz (Alt+1..4, F2, ↑ ↓ Home End Esc) ──────
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.altKey && e.key === '1') {
        e.preventDefault();
        setActiveTab(1);
      } else if (e.altKey && e.key === '2') {
        e.preventDefault();
        setActiveTab(2);
      } else if (e.altKey && e.key === '3') {
        e.preventDefault();
        setActiveTab(3);
      } else if (e.altKey && e.key === '4') {
        e.preventDefault();
        setActiveTab(4);
      } else if (e.key === 'F2') {
        e.preventDefault();
        if (!executing) executeReport(spec, 1);
      } else if (e.key === 'Escape') {
        if (showSaveModal) setShowSaveModal(false);
        if (showRuleModal) setShowRuleModal(false);
      } else if (activeTab === 3 && result && result.rows.length > 0) {
        const tag = (e.target as HTMLElement)?.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          setSelectedRowIndex((idx) => Math.min(result.rows.length - 1, idx + 1));
        } else if (e.key === 'ArrowUp') {
          e.preventDefault();
          setSelectedRowIndex((idx) => Math.max(0, idx - 1));
        } else if (e.key === 'Home') {
          e.preventDefault();
          setSelectedRowIndex(0);
        } else if (e.key === 'End') {
          e.preventDefault();
          setSelectedRowIndex(result.rows.length - 1);
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [activeTab, executing, executeReport, result, showRuleModal, showSaveModal, spec]);

  // ── Assistente IA + Perguntas Guiadas ──────────────────────────────────────
  const sendAssistantPrompt = async (customText?: string) => {
    const text = (customText ?? promptInput).trim();
    if (!text || assistantLoading) return;
    const token = getToken();
    if (!token) return;

    setChatMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: 'user', text }]);
    if (!customText) setPromptInput('');
    setAssistantLoading(true);

    try {
      const res = await fetch(`${API}/horus-direct/reports/assistant`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          message: text,
          current_spec: spec,
          answered_steps: answeredSteps,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast.error(err?.detail || 'Erro no assistente de relatórios.');
        return;
      }
      const data = await res.json();
      setSpec(data.spec);
      setAnsweredSteps(data.answered_steps || []);
      setNextQuestion(data.next_question || null);
      setReadyToRun(Boolean(data.ready_to_run));
      if (data.quota) setQuota(data.quota);
      setChatMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          text: data.assistant_message,
          provider: data.used_ai_provider,
          notice: data.ai_notice,
        },
      ]);
    } catch (err: any) {
      toast.error(`Erro ao contatar assistente: ${err?.message || err}`);
    } finally {
      setAssistantLoading(false);
    }
  };

  const handleQuickAnswer = async (opt: GuidedOption) => {
    const token = getToken();
    if (!token || assistantLoading) return;
    setChatMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: 'user', text: opt.label },
    ]);
    setAssistantLoading(true);
    try {
      const res = await fetch(`${API}/horus-direct/reports/assistant`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          current_spec: spec,
          answered_steps: answeredSteps,
          quick_answer: { step: opt.step, value: opt.value },
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast.error(err?.detail || 'Erro ao aplicar resposta.');
        return;
      }
      const data = await res.json();
      setSpec(data.spec);
      setAnsweredSteps(data.answered_steps || []);
      setNextQuestion(data.next_question || null);
      setReadyToRun(Boolean(data.ready_to_run));
      if (data.quota) setQuota(data.quota);
      setChatMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          text: data.assistant_message,
          provider: data.used_ai_provider,
        },
      ]);
    } catch (err: any) {
      toast.error(`Erro de rede: ${err?.message || err}`);
    } finally {
      setAssistantLoading(false);
    }
  };

  const handleRestartWizard = async () => {
    setSpec(DEFAULT_SPEC);
    setAnsweredSteps([]);
    setActiveTemplateId(null);
    setActiveTemplateName('Novo Relatório');
    setReadyToRun(false);
    setPublisherStepInput('');
    setChatMessages([
      {
        id: `reset-${Date.now()}`,
        role: 'assistant',
        text: 'Reiniciamos o assistente! Descreva o que você deseja analisar ou responda às perguntas guiadas abaixo.',
        provider: 'LOCAL_GUIDED',
      },
    ]);
    const token = getToken();
    if (!token) return;
    const res = await fetch(`${API}/horus-direct/reports/assistant`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify({ message: '', current_spec: DEFAULT_SPEC, answered_steps: [] }),
    });
    if (res.ok) {
      const data = await res.json();
      setNextQuestion(data.next_question || null);
    }
  };

  // ── Manipulação Manual do ReportSpec (Etapa 2) ─────────────────────────────
  const handleToggleBranch = (branchId: number | 'ALL') => {
    if (branchId === 'ALL') {
      setSpec((prev) => ({ ...prev, branch_ids: [] }));
      return;
    }
    setSpec((prev) => {
      const exists = prev.branch_ids.includes(branchId);
      const next = exists
        ? prev.branch_ids.filter((id) => id !== branchId)
        : [...prev.branch_ids, branchId];
      return { ...prev, branch_ids: next };
    });
  };

  const handleChangeGroupMode = (mode: GroupModeId) => {
    setSpec((prev) => {
      const allowedKeys = new Set(fields.filter((f) => f.modes.includes(mode)).map((f) => f.key));
      const nextCols =
        mode === 'EDITORA' || mode === 'FILIAL'
          ? [...(defaultColsByGroup[mode] || prev.columns)]
          : prev.columns.filter((c) => allowedKeys.has(c));
      const finalCols =
        nextCols.length > 0 ? nextCols : [...(defaultColsByGroup[mode] || DEFAULT_SPEC.columns)];
      const nextSort = allowedKeys.has(prev.sort_by) ? prev.sort_by : finalCols[0];
      return {
        ...prev,
        group_by: mode,
        columns: finalCols,
        sort_by: nextSort,
      };
    });
  };

  const handleToggleColumn = (colKey: string) => {
    setSpec((prev) => {
      const exists = prev.columns.includes(colKey);
      if (exists && prev.columns.length <= 1) {
        toast.warning('Mantenha pelo menos 1 coluna selecionada.');
        return prev;
      }
      const next = exists
        ? prev.columns.filter((c) => c !== colKey)
        : [...prev.columns, colKey];
      return { ...prev, columns: next };
    });
  };

  const handleMoveColumn = (colKey: string, dir: -1 | 1) => {
    setSpec((prev) => {
      const idx = prev.columns.indexOf(colKey);
      if (idx === -1) return prev;
      const target = idx + dir;
      if (target < 0 || target >= prev.columns.length) return prev;
      const copy = [...prev.columns];
      const [item] = copy.splice(idx, 1);
      copy.splice(target, 0, item);
      return { ...prev, columns: copy };
    });
  };

  const handleAddFilter = () => {
    setSpec((prev) => ({
      ...prev,
      filters: [...prev.filters, { field: 'editora', operator: 'contains', value: '' }],
    }));
  };

  const handleUpdateFilter = (idx: number, patch: Partial<ReportFilter>) => {
    setSpec((prev) => {
      const next = prev.filters.map((f, i) => {
        if (i !== idx) return f;
        const merged = { ...f, ...patch };
        if (patch.field && patch.field !== f.field) {
          const fMeta = fieldMap[patch.field];
          if (fMeta) {
            const isNumeric = fMeta.type === 'integer' || fMeta.type === 'currency' || fMeta.type === 'percent';
            merged.operator = isNumeric ? 'gt' : 'contains';
            merged.value = isNumeric ? 0 : '';
          }
        }
        return merged;
      });
      return { ...prev, filters: next };
    });
  };

  const handleRemoveFilter = (idx: number) => {
    setSpec((prev) => ({ ...prev, filters: prev.filters.filter((_, i) => i !== idx) }));
  };

  const searchPublishers = async (term: string) => {
    const token = getToken();
    if (!token || !horusSqlEnabled) return;
    setLoadingPublishers(true);
    try {
      const res = await fetch(
        `${API}/horus-direct/reports/publishers?q=${encodeURIComponent(term)}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (res.ok) {
        const data = await res.json();
        setPublisherSuggestions(data.publishers || []);
      }
    } catch {
      // silencioso no autocomplete
    } finally {
      setLoadingPublishers(false);
    }
  };

  // ── Salvar / Carregar / Excluir Modelos ────────────────────────────────────
  const openSaveModal = () => {
    setSaveName(activeTemplateId ? activeTemplateName : '');
    setSaveDesc('');
    setSaveShared(true);
    setShowSaveModal(true);
  };

  const handleSaveTemplate = async () => {
    const token = getToken();
    if (!token) return;
    if (saveName.trim().length < 2) {
      toast.error('Informe um nome com pelo menos 2 caracteres para o modelo.');
      return;
    }
    setSavingTemplate(true);
    try {
      const isUpdate = Boolean(activeTemplateId && saveName.trim() === activeTemplateName);
      const url = isUpdate
        ? `${API}/horus-direct/reports/templates/${activeTemplateId}`
        : `${API}/horus-direct/reports/templates`;
      const res = await fetch(url, {
        method: isUpdate ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          name: saveName.trim(),
          description: saveDesc.trim() || null,
          spec,
          is_shared: saveShared,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast.error(err?.detail || 'Erro ao salvar modelo.');
        return;
      }
      const data = await res.json();
      const saved: SavedTemplate = data.template;
      setActiveTemplateId(saved.id);
      setActiveTemplateName(saved.name);
      setTemplates((prev) => {
        const exists = prev.some((t) => t.id === saved.id);
        return exists ? prev.map((t) => (t.id === saved.id ? saved : t)) : [saved, ...prev];
      });
      setShowSaveModal(false);
      toast.success(`Modelo "${saved.name}" salvo com sucesso!`);
    } catch (err: any) {
      toast.error(`Erro ao salvar modelo: ${err?.message || err}`);
    } finally {
      setSavingTemplate(false);
    }
  };

  const handleDeleteTemplate = async (tpl: SavedTemplate) => {
    const token = getToken();
    if (!token) return;
    try {
      const res = await fetch(`${API}/horus-direct/reports/templates/${tpl.id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast.error(err?.detail || 'Erro ao excluir modelo.');
        return;
      }
      setTemplates((prev) => prev.filter((t) => t.id !== tpl.id));
      if (activeTemplateId === tpl.id) {
        setActiveTemplateId(null);
        setActiveTemplateName('Novo Relatório');
      }
      toast.success(`Modelo "${tpl.name}" removido.`);
    } catch (err: any) {
      toast.error(`Erro de rede: ${err?.message || err}`);
    }
  };

  const applyPresetOrTemplate = (
    name: string,
    targetSpec: ReportSpec,
    tplId: number | null = null,
    autoRun = false
  ) => {
    setSpec(targetSpec);
    setActiveTemplateId(tplId);
    setActiveTemplateName(name);
    setAnsweredSteps(['branches', 'stock_scope', 'grouping', 'publisher_scope']);
    setNextQuestion(null);
    setReadyToRun(true);
    toast.success(`Modelo "${name}" carregado.`);
    if (autoRun) {
      executeReport(targetSpec, 1);
    } else {
      setActiveTab(2);
    }
  };

  const handleSortHeader = (colKey: string) => {
    const meta = fieldMap[colKey];
    if (!meta?.sortable) return;
    const nextDir: 'ASC' | 'DESC' =
      spec.sort_by === colKey && spec.sort_dir === 'DESC' ? 'ASC' : 'DESC';
    const nextSpec: ReportSpec = { ...spec, sort_by: colKey, sort_dir: nextDir };
    setSpec(nextSpec);
    executeReport(nextSpec, 1);
  };

  // ── Agrupamento visual do Catálogo de Campos ───────────────────────────────
  const groupedCatalogFields = useMemo(() => {
    const q = fieldSearch.trim().toLowerCase();
    const groups: Record<string, FieldMeta[]> = {};
    for (const f of allowedFieldsForMode) {
      if (q && !f.label.toLowerCase().includes(q) && !f.key.toLowerCase().includes(q) && !f.group.toLowerCase().includes(q)) {
        continue;
      }
      if (!groups[f.group]) groups[f.group] = [];
      groups[f.group].push(f);
    }
    return groups;
  }, [allowedFieldsForMode, fieldSearch]);

  const selectedBranchesLabel = useMemo(() => {
    if (!spec.branch_ids.length) {
      return branches.length > 1 ? `Todas as filiais (${branches.length})` : branches[0]?.nome || 'Filial Principal';
    }
    const names = branches.filter((b) => spec.branch_ids.includes(b.id)).map((b) => b.nome);
    return names.length ? names.join(', ') : `${spec.branch_ids.length} filial(is)`;
  }, [branches, spec.branch_ids]);

  // ── Estados de Carregamento / Bloqueio ─────────────────────────────────────
  if (loadingBootstrap) {
    return (
      <div className="p-4 md:p-6 flex items-center justify-center min-h-[60vh]">
        <div className="flex items-center gap-3 text-slate-600 dark:text-slate-300 text-sm font-medium">
          <Loader2 className="w-5 h-5 animate-spin text-indigo-600" />
          Carregando Catálogo Semântico Horus Direct...
        </div>
      </div>
    );
  }

  if (bootstrapError) {
    return (
      <div className="p-4 md:p-6 max-w-3xl mx-auto">
        <div className="rounded-2xl border border-rose-200 dark:border-rose-900 bg-rose-50/70 dark:bg-rose-950/30 p-5 flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
          <div className="space-y-1">
            <h2 className="text-base font-bold text-rose-800 dark:text-rose-200">
              Não foi possível abrir Relatórios Dinâmicos
            </h2>
            <p className="text-sm text-rose-700 dark:text-rose-300">{bootstrapError}</p>
          </div>
        </div>
      </div>
    );
  }

  const currentRecordNumber =
    result && result.total_rows > 0
      ? (result.page - 1) * result.page_size + selectedRowIndex + 1
      : 0;

  return (
    <div className="p-3 md:p-6 space-y-4 max-w-[1600px] mx-auto">
      {/* ── BARRA DE COMANDO ÚNICA (SEM BOTÕES DUPLICADOS) ─────────────────── */}
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div className="flex items-start sm:items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-indigo-50 dark:bg-indigo-950/60 border border-indigo-100 dark:border-indigo-900 flex items-center justify-center shrink-0">
              <Sparkles className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-base font-bold text-slate-900 dark:text-white">
                  Relatórios Dinâmicos Horus Direct
                </h1>
                <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                  {activeTemplateName}
                </span>
                {quota && (
                  <span
                    title={quota.status_message || `Cota diária Gemini (${quota.resets_at})`}
                    className={`px-2.5 py-0.5 rounded-full text-xs font-semibold border ${
                      quota.blocked
                        ? 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700'
                        : quota.warning_80
                        ? 'bg-amber-50 dark:bg-amber-950/40 text-amber-800 dark:text-amber-300 border-amber-200 dark:border-amber-800'
                        : 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-800 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800'
                    }`}
                  >
                    {quota.blocked
                      ? 'Modo Guiado Local (0 custo)'
                      : `IA Gemini: ${quota.seller_used}/${quota.seller_limit} hoje`}
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Estoque, Preços, Custos &amp; Editoras Multi-Filial • Leitura segura <span className="font-mono">WITH (NOLOCK)</span>
              </p>
            </div>
          </div>

          {/* Ações Primárias Únicas */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => executeReport(spec, 1)}
              disabled={executing || !horusSqlEnabled}
              className="inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-[13px] font-semibold shadow-sm transition-colors cursor-pointer"
            >
              {executing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
              Executar (F2)
            </button>

            <button
              type="button"
              onClick={openSaveModal}
              className="inline-flex items-center justify-center gap-2 px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 text-[13px] font-semibold transition-colors cursor-pointer"
            >
              <Save className="w-4 h-4 text-slate-500" />
              Salvar Modelo
            </button>

            <button
              type="button"
              onClick={handleExportExcel}
              disabled={exporting || !horusSqlEnabled}
              className="inline-flex items-center justify-center gap-2 px-3.5 py-2 rounded-xl border border-emerald-200 dark:border-emerald-800 bg-emerald-50/70 dark:bg-emerald-950/30 hover:bg-emerald-100/80 dark:hover:bg-emerald-900/40 disabled:opacity-50 text-emerald-800 dark:text-emerald-300 text-[13px] font-semibold transition-colors cursor-pointer"
            >
              {exporting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
              Exportar Excel
            </button>
          </div>
        </div>

        {!horusSqlEnabled && (
          <div className="mt-3 rounded-xl border border-amber-200 dark:border-amber-900 bg-amber-50/70 dark:bg-amber-950/30 px-3.5 py-2.5 flex items-center gap-2.5 text-[13px] text-amber-800 dark:text-amber-300">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>
              A conexão <strong>Horus SQL Direct</strong> ainda não está ativa nesta empresa. Você já pode montar e salvar modelos, mas para executar consultas em tempo real ative o SQL Direct em Configurações.
            </span>
          </div>
        )}

        {quota?.warning_80 && quota.status_message && (
          <div className="mt-3 rounded-xl border border-amber-200 dark:border-amber-900 bg-amber-50/70 dark:bg-amber-950/30 px-3.5 py-2 flex items-center gap-2.5 text-[13px] text-amber-800 dark:text-amber-300">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{quota.status_message}</span>
          </div>
        )}
      </div>

      {/* ── ABAS DE JORNADA (Alt+1 .. Alt+4 — Rolável no Mobile) ───────────── */}
      <div className="flex items-center gap-2 overflow-x-auto pb-1">
        {[
          { id: 1 as const, label: 'Assistente Guiado (IA)', shortcut: 'Alt+1', icon: Sparkles },
          { id: 2 as const, label: 'Colunas & Filtros', shortcut: 'Alt+2', icon: Columns3 },
          {
            id: 3 as const,
            label: result ? `Planilha (${formatInt(result.total_rows)})` : 'Planilha de Resultado',
            shortcut: 'Alt+3',
            icon: FileSpreadsheet,
          },
          {
            id: 4 as const,
            label: `Modelos (${templates.length + systemPresets.length})`,
            shortcut: 'Alt+4',
            icon: BookmarkCheck,
          },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`shrink-0 inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-[13px] font-semibold border transition-colors cursor-pointer ${
                active
                  ? 'bg-indigo-600 text-white border-indigo-600 shadow-sm'
                  : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800'
              }`}
            >
              <Icon className="w-4 h-4" />
              <span>{tab.label}</span>
              <span
                className={`hidden md:inline-block px-1.5 py-0.5 rounded text-xs font-mono ${
                  active
                    ? 'bg-indigo-500/80 text-white'
                    : 'bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400'
                }`}
              >
                {tab.shortcut}
              </span>
            </button>
          );
        })}
      </div>

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* ETAPA 1 — ASSISTENTE GUIADO (IA + PERGUNTAS CLICÁVEIS)              */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {activeTab === 1 && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* Coluna Principal — Conversa & Perguntas Guiadas */}
          <div className="lg:col-span-8 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm flex flex-col min-h-[540px]">
            <div className="px-4 py-3 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-indigo-600" />
                <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                  Montagem Guiada por Perguntas
                </h2>
              </div>
              <button
                type="button"
                onClick={handleRestartWizard}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                Recomeçar
              </button>
            </div>

            {/* Thread de Mensagens */}
            <div className="flex-1 p-4 space-y-3 overflow-y-auto max-h-[430px]">
              {chatMessages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-[88%] rounded-2xl px-4 py-2.5 text-[13px] leading-relaxed ${
                      msg.role === 'user'
                        ? 'bg-indigo-600 text-white'
                        : 'bg-slate-50 dark:bg-slate-800/80 border border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-200'
                    }`}
                  >
                    <p>{msg.text}</p>
                    {msg.notice && (
                      <p className="mt-1.5 text-xs text-amber-700 dark:text-amber-300 flex items-center gap-1">
                        <Info className="w-3.5 h-3.5 shrink-0" />
                        <span>{msg.notice}</span>
                      </p>
                    )}
                  </div>
                </div>
              ))}

              {/* Pergunta Guiada Ativa (Cliques custam 0 tokens Gemini) */}
              {nextQuestion && (
                <div className="rounded-2xl border border-indigo-200 dark:border-indigo-900 bg-indigo-50/50 dark:bg-indigo-950/30 p-4 space-y-3">
                  <div>
                    <p className="text-sm font-bold text-indigo-950 dark:text-indigo-200">
                      {nextQuestion.question}
                    </p>
                    {nextQuestion.helper && (
                      <p className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">
                        {nextQuestion.helper}
                      </p>
                    )}
                  </div>

                  <div className="flex flex-wrap gap-2">
                    {nextQuestion.options.map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        disabled={assistantLoading}
                        onClick={() => handleQuickAnswer(opt)}
                        className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-indigo-200 dark:border-indigo-800 bg-white dark:bg-slate-900 hover:bg-indigo-600 hover:text-white hover:border-indigo-600 text-slate-800 dark:text-slate-200 text-[13px] font-semibold transition-colors cursor-pointer shadow-xs"
                      >
                        <span>{opt.label}</span>
                        {opt.badge && (
                          <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 text-xs font-medium">
                            {opt.badge}
                          </span>
                        )}
                      </button>
                    ))}
                  </div>

                  {nextQuestion.allow_text_input && (
                    <div className="flex flex-col sm:flex-row gap-2 pt-1">
                      <input
                        type="text"
                        value={publisherStepInput}
                        onChange={(e) => setPublisherStepInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' && publisherStepInput.trim()) {
                            handleQuickAnswer({
                              id: 'publisher_custom',
                              label: `Editora: ${publisherStepInput.trim()}`,
                              step: 'publisher_scope',
                              value: publisherStepInput.trim(),
                            });
                            setPublisherStepInput('');
                          }
                        }}
                        placeholder={nextQuestion.text_placeholder || 'Digite o nome da editora...'}
                        className="flex-1 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      />
                      <button
                        type="button"
                        disabled={!publisherStepInput.trim() || assistantLoading}
                        onClick={() => {
                          handleQuickAnswer({
                            id: 'publisher_custom',
                            label: `Editora: ${publisherStepInput.trim()}`,
                            step: 'publisher_scope',
                            value: publisherStepInput.trim(),
                          });
                          setPublisherStepInput('');
                        }}
                        className="px-4 py-2 rounded-xl bg-slate-900 dark:bg-indigo-600 text-white text-[13px] font-semibold disabled:opacity-40 cursor-pointer"
                      >
                        Aplicar Editora
                      </button>
                    </div>
                  )}
                </div>
              )}

              {readyToRun && !nextQuestion && (
                <div className="rounded-2xl border border-emerald-200 dark:border-emerald-900 bg-emerald-50/60 dark:bg-emerald-950/30 p-3.5 flex items-center gap-2.5 text-[13px] text-emerald-900 dark:text-emerald-200">
                  <ShieldCheck className="w-5 h-5 text-emerald-600 shrink-0" />
                  <span>
                    Relatório estruturado e pronto! Clique em <strong>Executar (F2)</strong> na barra superior para gerar a planilha do Horus ou ajuste colunas na aba <strong>Colunas &amp; Filtros (Alt+2)</strong>.
                  </span>
                </div>
              )}
              <div ref={chatEndRef} />
            </div>

            {/* Sugestões Rápidas + Campo de Texto Livre */}
            <div className="p-4 border-t border-slate-100 dark:border-slate-800 space-y-2.5 bg-slate-50/50 dark:bg-slate-950/40 rounded-b-2xl">
              <div className="flex items-center gap-2 overflow-x-auto pb-1">
                <span className="text-xs font-semibold text-slate-500 shrink-0">Exemplos:</span>
                {QUICK_PROMPTS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    disabled={assistantLoading}
                    onClick={() => sendAssistantPrompt(q)}
                    className="shrink-0 px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-indigo-400 text-xs font-medium text-slate-700 dark:text-slate-300 cursor-pointer"
                  >
                    {q}
                  </button>
                ))}
              </div>

              <div className="flex gap-2">
                <input
                  type="text"
                  value={promptInput}
                  onChange={(e) => setPromptInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      sendAssistantPrompt();
                    }
                  }}
                  placeholder="Peça em português: ex. 'Quero estoque da Filial 02 com ISBN, capa, custo e editora Record'..."
                  className="flex-1 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3.5 py-2.5 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
                <button
                  type="button"
                  disabled={!promptInput.trim() || assistantLoading}
                  onClick={() => sendAssistantPrompt()}
                  className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-slate-900 dark:bg-indigo-600 hover:bg-slate-800 dark:hover:bg-indigo-700 disabled:opacity-40 text-white text-[13px] font-semibold cursor-pointer"
                >
                  {assistantLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
                  <span className="hidden sm:inline">Enviar</span>
                </button>
              </div>
              {quota?.blocked && quota.status_message && (
                <p className="text-xs text-slate-500 dark:text-slate-400">{quota.status_message}</p>
              )}
            </div>
          </div>

          {/* Coluna Direita — Resumo Vivo do Relatório em Montagem */}
          <div className="lg:col-span-4 space-y-4">
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                  Resumo em Montagem
                </h2>
                <button
                  type="button"
                  onClick={() => setActiveTab(2)}
                  className="text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer"
                >
                  Personalizar (Alt+2)
                </button>
              </div>

              <div className="space-y-3 text-[13px]">
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-100 dark:border-slate-800">
                  <p className="text-xs font-semibold text-slate-500 uppercase">Filiais Selecionadas</p>
                  <p className="font-semibold text-slate-900 dark:text-white mt-0.5 flex items-center gap-1.5">
                    <Building2 className="w-4 h-4 text-indigo-600 shrink-0" />
                    <span>{selectedBranchesLabel}</span>
                  </p>
                </div>

                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-100 dark:border-slate-800">
                  <p className="text-xs font-semibold text-slate-500 uppercase">Visão / Agrupamento</p>
                  <p className="font-semibold text-slate-900 dark:text-white mt-0.5 flex items-center gap-1.5">
                    <Layers className="w-4 h-4 text-indigo-600 shrink-0" />
                    <span>{groupModes.find((m) => m.id === spec.group_by)?.label || spec.group_by}</span>
                  </p>
                </div>

                <div>
                  <p className="text-xs font-semibold text-slate-500 uppercase mb-1.5">
                    Colunas ({spec.columns.length})
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {spec.columns.map((c) => (
                      <span
                        key={c}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-indigo-50 dark:bg-indigo-950/50 border border-indigo-100 dark:border-indigo-900 text-xs font-semibold text-indigo-800 dark:text-indigo-300"
                      >
                        {fieldMap[c]?.label || c}
                        {spec.columns.length > 1 && (
                          <button
                            type="button"
                            onClick={() => handleToggleColumn(c)}
                            className="hover:text-rose-600 cursor-pointer"
                            aria-label={`Remover ${c}`}
                          >
                            <X className="w-3 h-3" />
                          </button>
                        )}
                      </span>
                    ))}
                  </div>
                </div>

                <div>
                  <p className="text-xs font-semibold text-slate-500 uppercase mb-1.5">
                    Filtros Ativos ({spec.filters.length})
                  </p>
                  {spec.filters.length === 0 ? (
                    <p className="text-xs text-slate-500">Nenhum filtro aplicado (traz catálogo completo da filial).</p>
                  ) : (
                    <div className="space-y-1.5">
                      {spec.filters.map((f, idx) => (
                        <div
                          key={`${f.field}-${idx}`}
                          className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-xs"
                        >
                          <span className="font-medium text-slate-800 dark:text-slate-200">
                            <strong>{fieldMap[f.field]?.label || f.field}</strong>{' '}
                            {operators.find((o) => o.id === f.operator)?.label || f.operator}{' '}
                            <span className="font-mono text-indigo-700 dark:text-indigo-300">
                              {fieldMap[f.field]?.type === 'currency'
                                ? formatMoney(Number(f.value))
                                : fieldMap[f.field]?.type === 'percent'
                                ? formatPercent(Number(f.value))
                                : String(f.value)}
                            </span>
                          </span>
                          <button
                            type="button"
                            onClick={() => handleRemoveFilter(idx)}
                            className="text-slate-400 hover:text-rose-600 cursor-pointer"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>

            {roadmapNote && (
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/60 p-3.5 text-xs text-slate-600 dark:text-slate-400 flex items-start gap-2">
                <DatabaseZap className="w-4 h-4 text-slate-500 shrink-0 mt-0.5" />
                <span>{roadmapNote}</span>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* ETAPA 2 — CONSTRUTOR MANUAL DE COLUNAS, FILIAIS & FILTROS           */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {activeTab === 2 && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* Esquerda: Filiais, Agrupamento e Catálogo de Campos */}
          <div className="lg:col-span-5 space-y-4">
            {/* Filiais */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                  <Building2 className="w-4 h-4 text-indigo-600" />
                  1. Filiais / Locais de Estoque
                </h2>
                <span className="text-xs text-slate-500">/logistics/branches</span>
              </div>

              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => handleToggleBranch('ALL')}
                  className={`px-3 py-1.5 rounded-xl text-[13px] font-semibold border transition-colors cursor-pointer ${
                    spec.branch_ids.length === 0
                      ? 'bg-indigo-600 text-white border-indigo-600'
                      : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700'
                  }`}
                >
                  Todas as filiais ({branches.length})
                </button>
                {branches.map((b) => {
                  const active = spec.branch_ids.includes(b.id);
                  return (
                    <button
                      key={b.id}
                      type="button"
                      onClick={() => handleToggleBranch(b.id)}
                      className={`px-3 py-1.5 rounded-xl text-[13px] font-semibold border transition-colors cursor-pointer text-left ${
                        active
                          ? 'bg-indigo-600 text-white border-indigo-600'
                          : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-indigo-400'
                      }`}
                    >
                      {b.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Agrupamento */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <Layers className="w-4 h-4 text-indigo-600" />
                2. Nível de Agrupamento
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {groupModes.map((m) => {
                  const active = spec.group_by === m.id;
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => handleChangeGroupMode(m.id)}
                      className={`p-3 rounded-xl border text-left transition-colors cursor-pointer ${
                        active
                          ? 'border-indigo-600 bg-indigo-50/70 dark:bg-indigo-950/40'
                          : 'border-slate-200 dark:border-slate-800 hover:border-slate-300'
                      }`}
                    >
                      <p className="text-[13px] font-bold text-slate-900 dark:text-white">{m.label}</p>
                      <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{m.description}</p>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Catálogo de Campos */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <Columns3 className="w-4 h-4 text-indigo-600" />
                3. Catálogo de Campos Horus
              </h2>
              <div className="relative">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={fieldSearch}
                  onChange={(e) => setFieldSearch(e.target.value)}
                  placeholder="Buscar campo (ex.: ISBN, Custo, Capa, Margem)..."
                  className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>

              <div className="space-y-3 max-h-[380px] overflow-y-auto pr-1">
                {Object.entries(groupedCatalogFields).map(([grp, grpFields]) => (
                  <div key={grp} className="space-y-1.5">
                    <p className="text-xs font-bold uppercase text-slate-500 dark:text-slate-400">
                      {grp}
                    </p>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                      {grpFields.map((f) => {
                        const checked = spec.columns.includes(f.key);
                        return (
                          <button
                            key={f.key}
                            type="button"
                            onClick={() => handleToggleColumn(f.key)}
                            className={`flex items-center justify-between gap-2 px-3 py-2 rounded-xl border text-[13px] font-medium transition-colors cursor-pointer ${
                              checked
                                ? 'bg-indigo-50 dark:bg-indigo-950/40 border-indigo-400 text-indigo-900 dark:text-indigo-200'
                                : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800'
                            }`}
                          >
                            <span className="truncate">{f.label}</span>
                            {checked && <Check className="w-4 h-4 text-indigo-600 shrink-0" />}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* Direita: Ordem das Colunas, Filtros Dinâmicos e Ordenação */}
          <div className="lg:col-span-7 space-y-4">
            {/* Ordem das Colunas */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                Ordem das Colunas na Planilha ({spec.columns.length})
              </h2>
              <div className="flex flex-wrap gap-2">
                {spec.columns.map((colKey, idx) => (
                  <div
                    key={colKey}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-[13px] font-semibold text-slate-800 dark:text-slate-200"
                  >
                    <span className="text-xs font-mono text-slate-400">{idx + 1}.</span>
                    <span>{fieldMap[colKey]?.label || colKey}</span>
                    <button
                      type="button"
                      disabled={idx === 0}
                      onClick={() => handleMoveColumn(colKey, -1)}
                      className="p-0.5 text-slate-500 hover:text-indigo-600 disabled:opacity-25 cursor-pointer"
                      title="Mover para esquerda"
                    >
                      <ArrowUp className="w-3.5 h-3.5 -rotate-90" />
                    </button>
                    <button
                      type="button"
                      disabled={idx === spec.columns.length - 1}
                      onClick={() => handleMoveColumn(colKey, 1)}
                      className="p-0.5 text-slate-500 hover:text-indigo-600 disabled:opacity-25 cursor-pointer"
                      title="Mover para direita"
                    >
                      <ArrowDown className="w-3.5 h-3.5 -rotate-90" />
                    </button>
                    {spec.columns.length > 1 && (
                      <button
                        type="button"
                        onClick={() => handleToggleColumn(colKey)}
                        className="p-0.5 text-slate-400 hover:text-rose-600 cursor-pointer"
                        title="Remover coluna"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>

            {/* Filtros Dinâmicos */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                  <Filter className="w-4 h-4 text-indigo-600" />
                  Filtros do Relatório ({spec.filters.length})
                </h2>
                <button
                  type="button"
                  onClick={handleAddFilter}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-indigo-50 dark:hover:bg-indigo-950/50 text-[13px] font-semibold text-indigo-700 dark:text-indigo-300 cursor-pointer"
                >
                  <Plus className="w-4 h-4" />
                  Adicionar Filtro
                </button>
              </div>

              {spec.filters.length === 0 ? (
                <p className="text-[13px] text-slate-500 py-3">
                  Nenhum filtro ativo. Clique em <strong>Adicionar Filtro</strong> para restringir por editora, saldo, preço de capa, custo ou margem.
                </p>
              ) : (
                <div className="space-y-2.5">
                  {spec.filters.map((flt, idx) => {
                    const meta = fieldMap[flt.field];
                    const fType: FieldType = meta?.type || 'text';
                    const validOps = operators.filter((op) => op.types.includes(fType));
                    return (
                      <div
                        key={`flt-${idx}`}
                        className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700"
                      >
                        <select
                          value={flt.field}
                          onChange={(e) => handleUpdateFilter(idx, { field: e.target.value })}
                          className="md:col-span-4 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-2 text-[13px] text-slate-900 dark:text-white"
                        >
                          {fields
                            .filter((f) => f.filterable)
                            .map((f) => (
                              <option key={f.key} value={f.key}>
                                {f.label}
                              </option>
                            ))}
                        </select>

                        <select
                          value={flt.operator}
                          onChange={(e) =>
                            handleUpdateFilter(idx, { operator: e.target.value as FilterOperator })
                          }
                          className="md:col-span-3 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-2 text-[13px] text-slate-900 dark:text-white"
                        >
                          {validOps.map((op) => (
                            <option key={op.id} value={op.id}>
                              {op.label}
                            </option>
                          ))}
                        </select>

                        <div className="md:col-span-4">
                          {fType === 'currency' ? (
                            <CurrencyInput
                              value={Number(flt.value) || 0}
                              onChangeValue={(v) => handleUpdateFilter(idx, { value: v })}
                              prefixStr="R$ "
                              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] font-mono text-slate-900 dark:text-white"
                            />
                          ) : fType === 'percent' ? (
                            <CurrencyInput
                              value={Number(flt.value) || 0}
                              onChangeValue={(v) => handleUpdateFilter(idx, { value: v })}
                              suffixStr="%"
                              max={100}
                              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] font-mono text-slate-900 dark:text-white"
                            />
                          ) : fType === 'integer' ? (
                            <input
                              type="text"
                              inputMode="numeric"
                              value={String(flt.value ?? '')}
                              onChange={(e) => {
                                const cleaned = e.target.value.replace(/[^0-9-]/g, '');
                                handleUpdateFilter(idx, { value: cleaned === '' || cleaned === '-' ? cleaned : Number(cleaned) });
                              }}
                              placeholder="0"
                              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] font-mono text-slate-900 dark:text-white"
                            />
                          ) : (
                            <div className="relative">
                              <input
                                type="text"
                                list={flt.field === 'editora' ? `pub-list-${idx}` : undefined}
                                value={String(flt.value ?? '')}
                                onFocus={() => {
                                  if (flt.field === 'editora' && publisherSuggestions.length === 0) {
                                    searchPublishers(String(flt.value || ''));
                                  }
                                }}
                                onChange={(e) => {
                                  handleUpdateFilter(idx, { value: e.target.value });
                                  if (flt.field === 'editora' && e.target.value.length >= 2) {
                                    searchPublishers(e.target.value);
                                  }
                                }}
                                placeholder={
                                  flt.field === 'editora'
                                    ? 'Digite a editora (autocomplete Horus)...'
                                    : 'Digite o valor...'
                                }
                                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                              />
                              {flt.field === 'editora' && (
                                <datalist id={`pub-list-${idx}`}>
                                  {publisherSuggestions.map((p) => (
                                    <option key={p.cod_editora} value={p.nome} />
                                  ))}
                                </datalist>
                              )}
                              {flt.field === 'editora' && loadingPublishers && (
                                <Loader2 className="w-3.5 h-3.5 animate-spin text-slate-400 absolute right-2.5 top-1/2 -translate-y-1/2" />
                              )}
                            </div>
                          )}
                        </div>

                        <div className="md:col-span-1 flex justify-end">
                          <button
                            type="button"
                            onClick={() => handleRemoveFilter(idx)}
                            className="p-2 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/30 cursor-pointer"
                            title="Remover filtro"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Ordenação & Paginação */}
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white mb-3 flex items-center gap-2">
                <ArrowUpDown className="w-4 h-4 text-indigo-600" />
                Ordenação e Tamanho da Página
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Ordenar por
                  </label>
                  <select
                    value={spec.sort_by}
                    onChange={(e) => setSpec((prev) => ({ ...prev, sort_by: e.target.value }))}
                    className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                  >
                    {allowedFieldsForMode
                      .filter((f) => f.sortable)
                      .map((f) => (
                        <option key={f.key} value={f.key}>
                          {f.label}
                        </option>
                      ))}
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Direção
                  </label>
                  <select
                    value={spec.sort_dir}
                    onChange={(e) =>
                      setSpec((prev) => ({ ...prev, sort_dir: e.target.value as 'ASC' | 'DESC' }))
                    }
                    className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                  >
                    <option value="DESC">Decrescente (Maior → Menor)</option>
                    <option value="ASC">Crescente (A → Z / Menor → Maior)</option>
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                    Linhas por página
                  </label>
                  <select
                    value={spec.limit}
                    onChange={(e) => setSpec((prev) => ({ ...prev, limit: Number(e.target.value) }))}
                    className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                  >
                    <option value={50}>50 registros</option>
                    <option value={100}>100 registros</option>
                    <option value={200}>200 registros</option>
                  </select>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* ETAPA 3 — PLANILHA RESULTADO (ESTILO EXCEL DE ALTA PRODUTIVIDADE)   */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {activeTab === 3 && (
        <div className="space-y-4">
          {executeError && (
            <div className="rounded-2xl border border-rose-200 dark:border-rose-900 bg-rose-50/80 dark:bg-rose-950/30 p-4 flex items-start gap-3 text-[13px] text-rose-800 dark:text-rose-200">
              <AlertTriangle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
              <div>
                <p className="font-bold">Erro ao consultar o Horus ERP</p>
                <p className="mt-0.5">{executeError}</p>
              </div>
            </div>
          )}

          {!result && !executing && !executeError && (
            <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-8 text-center space-y-2">
              <FileSpreadsheet className="w-10 h-10 text-slate-300 dark:text-slate-700 mx-auto" />
              <p className="text-sm font-bold text-slate-800 dark:text-slate-200">
                Nenhum relatório executado ainda
              </p>
              <p className="text-[13px] text-slate-500">
                Use <strong>Executar (F2)</strong> na barra superior para consultar os dados em tempo real no Horus ERP.
              </p>
            </div>
          )}

          {result && (
            <>
              {/* KPIs Consolidados */}
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4">
                  <p className="text-xs font-semibold text-slate-500 uppercase">Registros / SKUs</p>
                  <p className="text-lg font-bold font-mono text-slate-900 dark:text-white mt-1">
                    {formatInt(result.summary.total_rows)}
                  </p>
                  <p className="text-xs text-slate-500 mt-0.5">
                    SKUs ativos: <span className="font-mono">{formatInt(result.summary.total_skus)}</span>
                  </p>
                </div>

                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4">
                  <p className="text-xs font-semibold text-slate-500 uppercase">Unidades Disponíveis</p>
                  <p className="text-lg font-bold font-mono text-indigo-700 dark:text-indigo-400 mt-1">
                    {formatInt(result.summary.total_units_available)}
                  </p>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Saldo Físico: <span className="font-mono">{formatInt(result.summary.total_units_physical)}</span>
                  </p>
                </div>

                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4">
                  <p className="text-xs font-semibold text-slate-500 uppercase">Valor Estoque (Custo)</p>
                  <p className="text-lg font-bold font-mono text-emerald-700 dark:text-emerald-400 mt-1">
                    {formatMoney(result.summary.total_value_cost)}
                  </p>
                  <p className="text-xs text-slate-500 mt-0.5">Base: Custo Médio por Filial</p>
                </div>

                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4">
                  <p className="text-xs font-semibold text-slate-500 uppercase">Valor Estoque (Capa)</p>
                  <p className="text-lg font-bold font-mono text-slate-900 dark:text-white mt-1">
                    {formatMoney(result.summary.total_value_cover)}
                  </p>
                  <p className="text-xs text-slate-500 mt-0.5">Base: Preço de Capa Horus</p>
                </div>
              </div>

              {/* Faixa de Auditoria Transparente */}
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/70 px-3.5 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs text-slate-600 dark:text-slate-400">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="font-semibold text-slate-800 dark:text-slate-200">
                    Executado em {result.applied_rule.executed_at_brt} ({(result.applied_rule.duration_ms / 1000).toFixed(2)}s)
                  </span>
                  <span>• Filiais: {result.applied_rule.branches_used.join(' | ')}</span>
                </div>
                <button
                  type="button"
                  onClick={() => setShowRuleModal(true)}
                  className="inline-flex items-center gap-1.5 font-semibold text-indigo-600 dark:text-indigo-400 hover:underline shrink-0 cursor-pointer"
                >
                  <ShieldCheck className="w-4 h-4" />
                  Ver Regra Aplicada
                </button>
              </div>

              {/* Grade Estilo Excel (Mobile First com overflow-x-auto) */}
              <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
                <table className="min-w-full divide-y divide-slate-200 dark:divide-slate-800">
                  <thead className="bg-slate-50 dark:bg-slate-950 sticky top-0 z-10">
                    <tr>
                      <th className="px-3 py-2.5 text-left text-xs font-bold text-slate-500 w-12">
                        #
                      </th>
                      {result.columns.map((col) => {
                        const isSorted = spec.sort_by === col.key;
                        return (
                          <th
                            key={col.key}
                            onClick={() => handleSortHeader(col.key)}
                            className={`px-3 py-2.5 text-xs font-bold uppercase tracking-wide text-slate-700 dark:text-slate-300 select-none whitespace-nowrap ${
                              col.align === 'right'
                                ? 'text-right'
                                : col.align === 'center'
                                ? 'text-center'
                                : 'text-left'
                            } ${col.sortable ? 'cursor-pointer hover:bg-slate-100 dark:hover:bg-slate-800' : ''}`}
                          >
                            <span className="inline-flex items-center gap-1">
                              {col.label}
                              {isSorted &&
                                (spec.sort_dir === 'ASC' ? (
                                  <ArrowUp className="w-3.5 h-3.5 text-indigo-600" />
                                ) : (
                                  <ArrowDown className="w-3.5 h-3.5 text-indigo-600" />
                                ))}
                            </span>
                          </th>
                        );
                      })}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {result.rows.length === 0 ? (
                      <tr>
                        <td
                          colSpan={result.columns.length + 1}
                          className="px-4 py-10 text-center text-[13px] text-slate-500"
                        >
                          Nenhum registro encontrado no Horus para os filtros informados.
                        </td>
                      </tr>
                    ) : (
                      result.rows.map((row, idx) => {
                        const isSelected = idx === selectedRowIndex;
                        const absIdx = (result.page - 1) * result.page_size + idx + 1;
                        return (
                          <tr
                            key={`row-${absIdx}`}
                            onClick={() => setSelectedRowIndex(idx)}
                            className={`transition-colors cursor-pointer ${
                              isSelected
                                ? 'bg-indigo-50/80 dark:bg-indigo-950/50'
                                : idx % 2 === 1
                                ? 'bg-slate-50/40 dark:bg-slate-900/50 hover:bg-slate-100/60 dark:hover:bg-slate-800/50'
                                : 'hover:bg-slate-100/60 dark:hover:bg-slate-800/50'
                            }`}
                          >
                            <td className="px-3 py-2 text-xs font-mono text-slate-400 whitespace-nowrap">
                              {absIdx}
                            </td>
                            {result.columns.map((col) => {
                              const isMono = col.type !== 'text';
                              return (
                                <td
                                  key={col.key}
                                  className={`px-3 py-2 text-[13px] whitespace-nowrap ${
                                    isMono ? 'font-mono' : 'max-w-[340px] truncate'
                                  } ${
                                    col.align === 'right'
                                      ? 'text-right'
                                      : col.align === 'center'
                                      ? 'text-center'
                                      : 'text-left'
                                  } ${
                                    col.key === 'saldo_disponivel' && Number(row[col.key]) <= 0
                                      ? 'text-rose-600 dark:text-rose-400 font-semibold'
                                      : 'text-slate-800 dark:text-slate-200'
                                  }`}
                                  title={String(row[col.key] ?? '')}
                                >
                                  {formatCellValue(row[col.key], col.type)}
                                </td>
                              );
                            })}
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>

              {/* Barra Inferior de Navegação Estilo Access / Excel (|< < Registro X de N > >|) */}
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-4 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-[13px]">
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={result.page <= 1 || executing}
                    onClick={() => executeReport(spec, 1, result.page_size)}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
                    title="Primeira página"
                  >
                    <ChevronsLeft className="w-4 h-4" />
                  </button>
                  <button
                    type="button"
                    disabled={result.page <= 1 || executing}
                    onClick={() => executeReport(spec, result.page - 1, result.page_size)}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
                    title="Página anterior"
                  >
                    <ChevronLeft className="w-4 h-4" />
                  </button>

                  <span className="px-2.5 font-mono text-[13px] text-slate-700 dark:text-slate-300">
                    Registro <strong>{formatInt(currentRecordNumber)}</strong> de{' '}
                    <strong>{formatInt(result.total_rows)}</strong> (Pág. {result.page}/{result.total_pages})
                  </span>

                  <button
                    type="button"
                    disabled={result.page >= result.total_pages || executing}
                    onClick={() => executeReport(spec, result.page + 1, result.page_size)}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
                    title="Próxima página"
                  >
                    <ChevronRight className="w-4 h-4" />
                  </button>
                  <button
                    type="button"
                    disabled={result.page >= result.total_pages || executing}
                    onClick={() => executeReport(spec, result.total_pages, result.page_size)}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-35 cursor-pointer"
                    title="Última página"
                  >
                    <ChevronsRight className="w-4 h-4" />
                  </button>
                </div>

                <span className="text-xs text-slate-500">
                  Teclado: ↑ ↓ navegar • Home/End início/fim • F2 atualizar
                </span>
              </div>
            </>
          )}
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* ETAPA 4 — MODELOS SALVOS DA EMPRESA & PRESETS PRONTOS               */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {activeTab === 4 && (
        <div className="space-y-6">
          {/* Modelos Salvos do Seller */}
          <div className="space-y-3">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white">
              Meus Modelos Salvos ({templates.length})
            </h2>
            {templates.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-300 dark:border-slate-700 p-6 text-center text-[13px] text-slate-500">
                Você ainda não salvou nenhum modelo próprio. Monte seu relatório nas abas anteriores e clique em <strong>Salvar Modelo</strong> no topo.
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                {templates.map((tpl) => (
                  <div
                    key={tpl.id}
                    className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm flex flex-col justify-between gap-3"
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <h3 className="text-sm font-bold text-slate-900 dark:text-white">{tpl.name}</h3>
                        <button
                          type="button"
                          onClick={() => handleDeleteTemplate(tpl)}
                          className="p-1 text-slate-400 hover:text-rose-600 cursor-pointer"
                          title="Excluir modelo"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                      {tpl.description && (
                        <p className="text-xs text-slate-500 mt-1">{tpl.description}</p>
                      )}
                      <p className="text-xs text-slate-400 mt-2">
                        Atualizado em {tpl.updated_at || tpl.created_at || '—'}
                      </p>
                    </div>
                    <div className="flex items-center gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
                      <button
                        type="button"
                        onClick={() => applyPresetOrTemplate(tpl.name, tpl.spec, tpl.id, false)}
                        className="flex-1 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer"
                      >
                        Editar
                      </button>
                      <button
                        type="button"
                        onClick={() => applyPresetOrTemplate(tpl.name, tpl.spec, tpl.id, true)}
                        className="flex-1 px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-semibold cursor-pointer"
                      >
                        Abrir Planilha
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Presets Oficiais Prontos */}
          <div className="space-y-3">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white">
              Modelos Prontos do Sistema ({systemPresets.length})
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {systemPresets.map((preset) => (
                <div
                  key={preset.code}
                  className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm flex flex-col justify-between gap-3"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="px-2 py-0.5 rounded bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 text-xs font-bold">
                        OFICIAL
                      </span>
                      <span className="text-xs text-slate-500">
                        {groupModes.find((m) => m.id === preset.spec.group_by)?.label}
                      </span>
                    </div>
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white mt-2">
                      {preset.name}
                    </h3>
                    <p className="text-xs text-slate-500 mt-1">{preset.description}</p>
                  </div>
                  <div className="flex items-center gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
                    <button
                      type="button"
                      onClick={() => applyPresetOrTemplate(preset.name, preset.spec, null, false)}
                      className="flex-1 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer"
                    >
                      Customizar
                    </button>
                    <button
                      type="button"
                      onClick={() => applyPresetOrTemplate(preset.name, preset.spec, null, true)}
                      className="flex-1 px-3 py-1.5 rounded-xl bg-slate-900 dark:bg-indigo-600 hover:bg-slate-800 text-white text-[13px] font-semibold cursor-pointer"
                    >
                      Gerar Agora
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL: SALVAR MODELO ───────────────────────────────────────────── */}
      {showSaveModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-slate-900 dark:text-white">
                Salvar Modelo de Relatório
              </h3>
              <button
                type="button"
                onClick={() => setShowSaveModal(false)}
                className="p-1 text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Nome do Modelo *
                </label>
                <input
                  type="text"
                  value={saveName}
                  onChange={(e) => setSaveName(e.target.value)}
                  placeholder="Ex.: Estoque Filial 02 com Custo e Capa"
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1">
                  Descrição (opcional)
                </label>
                <textarea
                  rows={2}
                  value={saveDesc}
                  onChange={(e) => setSaveDesc(e.target.value)}
                  placeholder="Observação rápida para a equipe..."
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-[13px] text-slate-900 dark:text-white"
                />
              </div>

              <label className="flex items-center gap-2 text-[13px] text-slate-700 dark:text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={saveShared}
                  onChange={(e) => setSaveShared(e.target.checked)}
                  className="rounded border-slate-300 text-indigo-600"
                />
                Compartilhar com todos os usuários desta empresa
              </label>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowSaveModal(false)}
                className="px-4 py-2 rounded-xl border border-slate-200 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-300 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={savingTemplate}
                onClick={handleSaveTemplate}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-semibold disabled:opacity-50 cursor-pointer"
              >
                {savingTemplate && <Loader2 className="w-4 h-4 animate-spin" />}
                Salvar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL: VER REGRA APLICADA (TRANSPARÊNCIA TOTAL) ────────────────── */}
      {showRuleModal && result && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-2xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xl p-5 space-y-4 max-h-[85vh] overflow-y-auto">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-emerald-600" />
                Auditoria — Regra Aplicada no Horus ERP
              </h3>
              <button
                type="button"
                onClick={() => setShowRuleModal(false)}
                className="p-1 text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-3 text-[13px]">
              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60">
                <p className="text-xs font-bold uppercase text-slate-500">Tabelas Horus Consultadas (Somente Leitura)</p>
                <p className="font-mono text-xs text-slate-800 dark:text-slate-200 mt-1">
                  {result.applied_rule.tables_used.join(' • ')}
                </p>
              </div>

              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60">
                <p className="text-xs font-bold uppercase text-slate-500">Filiais e Locais Aplicados</p>
                <ul className="list-disc pl-5 mt-1 space-y-0.5 text-slate-800 dark:text-slate-200">
                  {result.applied_rule.branches_used.map((b) => (
                    <li key={b}>{b}</li>
                  ))}
                </ul>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60">
                  <p className="text-xs font-bold uppercase text-slate-500">Paginação Horus</p>
                  <p className="font-mono text-xs text-slate-800 dark:text-slate-200 mt-1">
                    {result.applied_rule.pagination_mode}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60">
                  <p className="text-xs font-bold uppercase text-slate-500">Tempo &amp; Horário (Brasília)</p>
                  <p className="font-mono text-xs text-slate-800 dark:text-slate-200 mt-1">
                    {result.applied_rule.executed_at_brt} ({result.applied_rule.duration_ms} ms)
                  </p>
                </div>
              </div>

              {isMaster && result.applied_rule.sql_preview && (
                <div className="p-3 rounded-xl bg-slate-950 text-emerald-300 overflow-x-auto">
                  <p className="text-xs font-bold uppercase text-slate-400 mb-1.5">
                    T-SQL Compilado (Visível apenas para Master)
                  </p>
                  <pre className="text-xs font-mono whitespace-pre-wrap">
                    {result.applied_rule.sql_preview}
                  </pre>
                </div>
              )}
            </div>

            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setShowRuleModal(false)}
                className="px-4 py-2 rounded-xl bg-slate-900 dark:bg-indigo-600 text-white text-[13px] font-semibold cursor-pointer"
              >
                Fechar
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
