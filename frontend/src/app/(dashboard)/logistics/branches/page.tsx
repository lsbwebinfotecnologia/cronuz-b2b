'use client';

import { useState, useEffect, useMemo } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  AlertTriangle,
  Building,
  Check,
  CheckCircle2,
  DatabaseZap,
  Edit2,
  Loader2,
  MapPin,
  Plus,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import { getToken } from '@/lib/auth';
import { toast } from 'sonner';

type Branch = {
  id: number;
  nome: string;
  cnpj: string | null;
  cod_empresa: string;
  cod_filial: string;
  cod_local?: string | null;
  cod_local_estoque?: string[] | null;
  active: boolean;
};

type HorusLocalOption = {
  cod_local: string;
  nom_local: string;
  sta_armazenagem?: string;
  is_venda_disponivel?: boolean;
  tipo_label?: string;
  tip_local?: string;
};

type HorusBranchOption = {
  cod_empresa: string;
  cod_filial: string;
  nome: string;
  razao_social: string;
  cnpj: string;
  cnpj_digits: string;
  locals: HorusLocalOption[];
};

function normCode(val?: string | null): string {
  const s = String(val ?? '').trim();
  if (/^\d+$/.test(s)) return String(parseInt(s, 10));
  return s;
}

function onlyDigits(val?: string | null): string {
  return String(val ?? '').replace(/\D/g, '');
}

function isValidCnpjDigits(digits: string): boolean {
  if (digits.length !== 14) return false;
  if (/^(\d)\1{13}$/.test(digits)) return false;

  const calcDv = (seq: string, weights: number[]): number => {
    let sum = 0;
    for (let i = 0; i < weights.length; i += 1) {
      sum += Number(seq[i]) * weights[i];
    }
    const rem = sum % 11;
    return rem < 2 ? 0 : 11 - rem;
  };

  const w1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2];
  const dv1 = calcDv(digits.slice(0, 12), w1);
  if (dv1 !== Number(digits[12])) return false;

  const w2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2];
  const dv2 = calcDv(digits.slice(0, 13), w2);
  return dv2 === Number(digits[13]);
}

function normalizeCnpjDigits(val?: string | null): string {
  const d = onlyDigits(val);
  if (d.length > 0 && d.length < 14) {
    const padded = d.padStart(14, '0');
    if (isValidCnpjDigits(padded)) return padded;
  }
  return d;
}

function isValidCnpj(val?: string | null): boolean {
  const d = normalizeCnpjDigits(val);
  return isValidCnpjDigits(d);
}

function formatCnpjMask(val?: string | null): string {
  const d = onlyDigits(val).slice(0, 14);
  if (d.length <= 2) return d;
  if (d.length <= 5) return `${d.slice(0, 2)}.${d.slice(2)}`;
  if (d.length <= 8) return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5)}`;
  if (d.length <= 12) return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8)}`;
  return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8, 12)}-${d.slice(12, 14)}`;
}

function formatCnpjDisplay(val?: string | null): string {
  if (!val) return '—';
  const d = normalizeCnpjDigits(val);
  if (d.length === 14) return formatCnpjMask(d);
  return val;
}

function extractBranchActiveLocals(branch: Branch): string[] {
  const out: string[] = [];
  if (Array.isArray(branch.cod_local_estoque)) {
    for (const raw of branch.cod_local_estoque) {
      const c = normCode(raw);
      if (c && !out.includes(c)) out.push(c);
    }
  }
  if (branch.cod_local) {
    for (const part of String(branch.cod_local).split(/[,;]/)) {
      const c = normCode(part);
      if (c && !out.includes(c)) out.push(c);
    }
  }
  return out;
}

function branchKey(emp?: string | null, fil?: string | null): string {
  return `${normCode(emp)}::${normCode(fil)}`;
}

export default function BranchesPage() {
  const [branches, setBranches] = useState<Branch[]>([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);

  // Horus Direct catalog state
  const [horusSqlEnabled, setHorusSqlEnabled] = useState(false);
  const [horusCatalog, setHorusCatalog] = useState<HorusBranchOption[]>([]);
  const [horusCatalogLoading, setHorusCatalogLoading] = useState(false);
  const [horusCatalogError, setHorusCatalogError] = useState<string | null>(null);
  const [manualMode, setManualMode] = useState(false);

  // Form states (shared for Create and Edit)
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [nome, setNome] = useState('');
  const [cnpj, setCnpj] = useState('');
  const [codEmpresa, setCodEmpresa] = useState('');
  const [codFilial, setCodFilial] = useState('');
  const [selectedLocais, setSelectedLocais] = useState<string[]>([]);
  const [manualLocaisText, setManualLocaisText] = useState('');

  const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

  useEffect(() => {
    fetchBranches();
    fetchHorusCatalog();
  }, []);

  async function fetchBranches() {
    setLoading(true);
    try {
      const token = getToken();
      const res = await fetch(`${apiUrl}/logistics/branches`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error('Erro ao buscar filiais');
      const data = await res.json();
      setBranches(data);
    } catch {
      toast.error('Não foi possível carregar as filiais.');
    } finally {
      setLoading(false);
    }
  }

  async function fetchHorusCatalog(showToast = false) {
    setHorusCatalogLoading(true);
    setHorusCatalogError(null);
    try {
      const token = getToken();
      const res = await fetch(`${apiUrl}/logistics/branches/horus-catalog`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) return;
      const data = await res.json();
      setHorusSqlEnabled(Boolean(data.horus_sql_enabled));
      setHorusCatalog(Array.isArray(data.branches) ? data.branches : []);
      setHorusCatalogError(data.error || null);
      if (showToast && data.horus_sql_enabled && !data.error) {
        toast.success(`Catálogo do Horus atualizado (${(data.branches || []).length} filiais).`);
      }
    } catch {
      // Silencioso no boot inicial; permite cadastro manual se o Horus estiver offline
    } finally {
      setHorusCatalogLoading(false);
    }
  }

  // Lookup maps from Horus Direct catalog
  const horusByKey = useMemo(() => {
    const map = new Map<string, HorusBranchOption>();
    for (const hb of horusCatalog) {
      map.set(branchKey(hb.cod_empresa, hb.cod_filial), hb);
    }
    return map;
  }, [horusCatalog]);

  const horusByCnpj = useMemo(() => {
    const map = new Map<string, HorusBranchOption>();
    for (const hb of horusCatalog) {
      const normD = normalizeCnpjDigits(hb.cnpj_digits || hb.cnpj);
      if (normD.length === 14) {
        map.set(normD, hb);
      }
    }
    return map;
  }, [horusCatalog]);

  const activeKeyCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const b of branches) {
      const k = branchKey(b.cod_empresa, b.cod_filial);
      counts.set(k, (counts.get(k) || 0) + 1);
    }
    return counts;
  }, [branches]);

  const usedKeysByOtherBranches = useMemo(() => {
    const set = new Set<string>();
    for (const b of branches) {
      if (editingId !== null && b.id === editingId) continue;
      set.add(branchKey(b.cod_empresa, b.cod_filial));
    }
    return set;
  }, [branches, editingId]);

  const selectedHorusKey = codEmpresa && codFilial ? branchKey(codEmpresa, codFilial) : '';
  const selectedHorusBranch = selectedHorusKey ? horusByKey.get(selectedHorusKey) || null : null;
  const useHorusPicker = horusSqlEnabled && horusCatalog.length > 0 && !manualMode;

  // Live CNPJ status in form
  const formCnpjDigits = useMemo(() => normalizeCnpjDigits(cnpj), [cnpj]);
  const formCnpjHasInput = cnpj.trim().length > 0;
  const formCnpjIsValid = !formCnpjHasInput || isValidCnpjDigits(formCnpjDigits);
  const horusOfficialCnpjDigits = selectedHorusBranch
    ? normalizeCnpjDigits(selectedHorusBranch.cnpj_digits || selectedHorusBranch.cnpj)
    : '';
  const formCnpjDiffersFromHorus = Boolean(
    formCnpjHasInput &&
      horusOfficialCnpjDigits.length === 14 &&
      formCnpjDigits !== horusOfficialCnpjDigits
  );

  // Audit each registered branch against Horus Direct & CNPJ check-digits
  const branchDiagnostics = useMemo(() => {
    const diag = new Map<
      number,
      {
        issues: string[];
        resolvedLocals: { code: string; name: string | null; isVenda: boolean }[];
        suggestedHorus?: HorusBranchOption;
        horusOfficialCnpj?: string;
      }
    >();

    for (const b of branches) {
      const issues: string[] = [];
      const k = branchKey(b.cod_empresa, b.cod_filial);
      const hb = horusByKey.get(k);
      const bDigits = normalizeCnpjDigits(b.cnpj);
      const activeLocs = extractBranchActiveLocals(b);
      let suggestedHorus: HorusBranchOption | undefined;

      if (b.cnpj && b.cnpj.trim() && !isValidCnpjDigits(bDigits)) {
        issues.push('CNPJ inválido (dígito verificador incorreto)');
      }

      if ((activeKeyCounts.get(k) || 0) > 1) {
        issues.push('Empresa/Filial duplicada');
      }

      const resolvedLocals: { code: string; name: string | null; isVenda: boolean }[] = [];

      if (horusSqlEnabled && horusCatalog.length > 0) {
        if (!hb) {
          issues.push('Empresa/Filial não encontrada no Horus');
          for (const lc of activeLocs) {
            resolvedLocals.push({ code: lc, name: null, isVenda: true });
          }
        } else {
          const hbDigits = normalizeCnpjDigits(hb.cnpj_digits || hb.cnpj);
          if (bDigits.length > 0 && hbDigits.length === 14 && bDigits !== hbDigits) {
            issues.push(
              `CNPJ diverge do Horus (no Horus: ${hb.cnpj || formatCnpjMask(hbDigits)} — ${hb.nome})`
            );
            if (bDigits.length === 14) {
              suggestedHorus = horusByCnpj.get(bDigits);
            }
          }

          for (const lc of activeLocs) {
            const foundLoc = hb.locals.find((l) => normCode(l.cod_local) === lc);
            if (foundLoc) {
              resolvedLocals.push({
                code: lc,
                name: foundLoc.nom_local,
                isVenda: foundLoc.is_venda_disponivel !== false,
              });
            } else {
              resolvedLocals.push({ code: lc, name: null, isVenda: false });
              issues.push(`Local ${lc} não pertence ou está inativo na Filial ${hb.cod_filial}`);
            }
          }
        }
      } else {
        for (const lc of activeLocs) {
          resolvedLocals.push({ code: lc, name: null, isVenda: true });
        }
      }

      diag.set(b.id, {
        issues,
        resolvedLocals,
        suggestedHorus,
        horusOfficialCnpj: hb?.cnpj || undefined,
      });
    }
    return diag;
  }, [branches, horusSqlEnabled, horusCatalog, horusByKey, horusByCnpj, activeKeyCounts]);

  const totalBranchesWithIssues = useMemo(() => {
    let count = 0;
    branchDiagnostics.forEach((v) => {
      if (v.issues.length > 0) count += 1;
    });
    return count;
  }, [branchDiagnostics]);

  function syncLocaisState(nextCodes: string[]) {
    const uniq: string[] = [];
    for (const raw of nextCodes) {
      const c = normCode(raw);
      if (c && !uniq.includes(c)) uniq.push(c);
    }
    setSelectedLocais(uniq);
    setManualLocaisText(uniq.join(', '));
  }

  function handleManualLocaisChange(rawText: string) {
    setManualLocaisText(rawText);
    const parsed: string[] = [];
    for (const part of rawText.split(/[,;]/)) {
      const c = normCode(part);
      if (c && !parsed.includes(c)) parsed.push(c);
    }
    setSelectedLocais(parsed);
  }

  function toggleHorusLocal(codeRaw: string) {
    const code = normCode(codeRaw);
    if (!code) return;
    if (selectedLocais.includes(code)) {
      syncLocaisState(selectedLocais.filter((c) => c !== code));
    } else {
      syncLocaisState([...selectedLocais, code]);
    }
  }

  function selectOnlyVendaDisponivelLocals(hb?: HorusBranchOption | null) {
    const target = hb || selectedHorusBranch;
    if (!target) return;
    const vendaCodes = target.locals
      .filter((l) => l.is_venda_disponivel !== false)
      .map((l) => normCode(l.cod_local));
    syncLocaisState(vendaCodes);
  }

  function selectAllBranchLocals(hb?: HorusBranchOption | null) {
    const target = hb || selectedHorusBranch;
    if (!target) return;
    syncLocaisState(target.locals.map((l) => normCode(l.cod_local)));
  }

  function resetForm() {
    setEditingId(null);
    setNome('');
    setCnpj('');
    setCodEmpresa('');
    setCodFilial('');
    setSelectedLocais([]);
    setManualLocaisText('');
    setManualMode(false);
  }

  function openCreateForm() {
    resetForm();
    setIsFormOpen(true);
  }

  function startEdit(branch: Branch) {
    const activeLocs = extractBranchActiveLocals(branch);
    setEditingId(branch.id);
    setNome(branch.nome);
    setCnpj(branch.cnpj ? formatCnpjMask(branch.cnpj) : '');
    setCodEmpresa(normCode(branch.cod_empresa));
    setCodFilial(normCode(branch.cod_filial));
    syncLocaisState(activeLocs);
    setManualMode(false);
    setIsFormOpen(true);
  }

  function closeForm() {
    setIsFormOpen(false);
    resetForm();
  }

  function handleSelectHorusBranch(key: string) {
    if (!key) {
      setCodEmpresa('');
      setCodFilial('');
      syncLocaisState([]);
      return;
    }
    const hb = horusByKey.get(key);
    if (!hb) return;

    const prevHorus = selectedHorusBranch;
    setCodEmpresa(hb.cod_empresa);
    setCodFilial(hb.cod_filial);
    setCnpj(hb.cnpj ? formatCnpjMask(hb.cnpj) : '');

    if (editingId === null || !nome.trim() || (prevHorus && nome.trim() === prevHorus.nome)) {
      setNome(hb.nome);
    }

    // Mantém locais já selecionados caso pertençam à nova filial; caso contrário, pré-seleciona todos os locais Venda Disponível ('V')
    const validInNew = selectedLocais.filter((code) =>
      hb.locals.some((l) => normCode(l.cod_local) === normCode(code))
    );
    if (validInNew.length > 0 && prevHorus && branchKey(prevHorus.cod_empresa, prevHorus.cod_filial) === key) {
      syncLocaisState(validInNew);
    } else {
      const vendaCodes = hb.locals
        .filter((l) => l.is_venda_disponivel !== false)
        .map((l) => normCode(l.cod_local));
      if (vendaCodes.length > 0) {
        syncLocaisState(vendaCodes);
      } else if (hb.locals.length === 1) {
        syncLocaisState([normCode(hb.locals[0].cod_local)]);
      } else {
        syncLocaisState([]);
      }
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!nome.trim() || !codEmpresa.trim() || !codFilial.trim()) {
      toast.error('Selecione ou preencha os campos obrigatórios (Nome, Empresa e Filial).');
      return;
    }

    if (cnpj.trim() && !isValidCnpj(cnpj)) {
      toast.error('CNPJ inválido! Verifique os 14 dígitos e o dígito verificador.');
      return;
    }

    const formattedCnpj = cnpj.trim() ? formatCnpjMask(normalizeCnpjDigits(cnpj)) : null;

    setSubmitting(true);
    try {
      const token = getToken();
      const isEdit = editingId !== null;
      const url = isEdit
        ? `${apiUrl}/logistics/branches/${editingId}`
        : `${apiUrl}/logistics/branches`;
      const res = await fetch(url, {
        method: isEdit ? 'PUT' : 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          nome: nome.trim(),
          cnpj: formattedCnpj,
          cod_empresa: codEmpresa.trim(),
          cod_filial: codFilial.trim(),
          cod_local: selectedLocais.length > 0 ? selectedLocais[0] : null,
          cod_local_estoque: selectedLocais,
          ...(isEdit ? {} : { active: true }),
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        const msg = Array.isArray(err?.detail)
          ? err.detail
              .map((d: { msg?: string }) => String(d?.msg || '').replace(/^Value error,\s*/i, ''))
              .filter(Boolean)
              .join(' ')
          : err?.detail;
        toast.error(msg || (isEdit ? 'Erro ao atualizar filial.' : 'Erro ao cadastrar filial.'));
        return;
      }
      toast.success(isEdit ? 'Filial e locais ativos atualizados com sucesso!' : 'Filial cadastrada com sucesso!');
      closeForm();
      fetchBranches();
    } catch {
      toast.error('Erro de conexão ao salvar filial.');
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDelete(id: number) {
    setDeletingId(id);
    try {
      const token = getToken();
      const res = await fetch(`${apiUrl}/logistics/branches/${id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error();
      toast.success('Filial desativada com sucesso.');
      if (editingId === id) closeForm();
      fetchBranches();
    } catch {
      toast.error('Erro ao desativar filial.');
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <div className="flex flex-col h-full overflow-y-auto pb-12 bg-slate-50 dark:bg-slate-950">
      {/* Header */}
      <div className="p-4 sm:p-6 border-b border-slate-200 dark:border-slate-800 bg-white/80 dark:bg-slate-950/80 backdrop-blur-md sticky top-0 z-10 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg sm:text-xl font-bold text-slate-900 dark:text-white flex items-center gap-2">
              <Building className="h-5 w-5 text-indigo-500" /> Filiais do Seller
            </h2>
            {horusSqlEnabled && (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800">
                <DatabaseZap className="h-3.5 w-3.5" />
                {horusCatalogLoading
                  ? 'Consultando Horus...'
                  : `Horus Direct (${horusCatalog.length} filiais)`}
              </span>
            )}
          </div>
          <p className="text-[13px] text-slate-500 dark:text-slate-400 mt-1">
            {horusSqlEnabled
              ? 'Selecione diretamente a Filial e marque os Locais de Estoque do Horus ativos para visualização em Análise de Itens, Compras e Relatórios.'
              : 'Cadastre as filiais físicas e os locais de estoque ativos para integração com o ERP Horus.'}
          </p>
        </div>

        <div className="flex items-center gap-2">
          {horusSqlEnabled && (
            <button
              type="button"
              onClick={() => fetchHorusCatalog(true)}
              disabled={horusCatalogLoading}
              className="inline-flex items-center gap-1.5 px-3 py-2 text-[13px] font-semibold text-slate-700 dark:text-slate-200 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl hover:bg-slate-50 dark:hover:bg-slate-800 transition cursor-pointer disabled:opacity-50"
              title="Atualizar lista de filiais e locais direto do Horus"
            >
              <RefreshCw className={`h-4 w-4 ${horusCatalogLoading ? 'animate-spin' : ''}`} />
              <span className="hidden sm:inline">Sincronizar Horus</span>
            </button>
          )}
          {!isFormOpen && (
            <button
              type="button"
              onClick={openCreateForm}
              className="inline-flex items-center gap-2 px-4 py-2 text-[13px] font-semibold text-white bg-indigo-600 rounded-xl hover:bg-indigo-700 transition shadow-sm cursor-pointer"
            >
              <Plus className="h-4 w-4" /> Cadastrar Filial
            </button>
          )}
        </div>
      </div>

      <div className="p-4 sm:p-6 max-w-6xl w-full space-y-5">
        {/* Aviso caso Horus Direct falhe ao carregar catálogo */}
        {horusCatalogError && (
          <div className="rounded-2xl border border-amber-200 dark:border-amber-900 bg-amber-50/80 dark:bg-amber-950/30 p-4 flex items-start gap-3 text-[13px] text-amber-800 dark:text-amber-200">
            <AlertTriangle className="h-5 w-5 text-amber-600 shrink-0 mt-0.5" />
            <div>
              <p className="font-bold">Catálogo do Horus temporariamente indisponível</p>
              <p className="mt-0.5 text-xs">{horusCatalogError} Você ainda pode cadastrar ou editar manualmente.</p>
            </div>
          </div>
        )}

        {/* Alerta de divergências detectadas em tempo real contra o Horus */}
        {totalBranchesWithIssues > 0 && (
          <div className="rounded-2xl border border-rose-200 dark:border-rose-900 bg-rose-50/80 dark:bg-rose-950/30 p-4 flex items-start gap-3 text-[13px] text-rose-800 dark:text-rose-200">
            <AlertTriangle className="h-5 w-5 text-rose-600 shrink-0 mt-0.5" />
            <div>
              <p className="font-bold">
                {totalBranchesWithIssues === 1
                  ? '1 filial cadastrada apresenta divergência ou CNPJ inválido'
                  : `${totalBranchesWithIssues} filiais cadastradas apresentam divergência ou CNPJ inválido`}
              </p>
              <p className="mt-0.5 text-xs">
                Clique em <strong>Editar</strong> na linha sinalizada abaixo para corrigir o CNPJ ou vincular os Locais de Estoque direto do Horus.
              </p>
            </div>
          </div>
        )}

        {/* Form panel (Create & Edit) */}
        <AnimatePresence>
          {isFormOpen && (
            <motion.div
              initial={{ opacity: 0, y: -12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -12 }}
              className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4 sm:p-6 shadow-sm"
            >
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-4">
                <h3 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                  {editingId !== null ? 'Editar Filial' : 'Nova Filial'}
                  {useHorusPicker && (
                    <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300">
                      Seleção Direta do Horus
                    </span>
                  )}
                </h3>
                {horusSqlEnabled && horusCatalog.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setManualMode((v) => !v)}
                    className="text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline self-start sm:self-auto cursor-pointer"
                  >
                    {manualMode ? 'Voltar para seleção direta do Horus' : 'Informar códigos manualmente'}
                  </button>
                )}
              </div>

              <form onSubmit={handleSubmit} className="space-y-4">
                {useHorusPicker ? (
                  <>
                    {/* Linha 1: Filial Horus + Nome de Exibição + CNPJ */}
                    <div className="grid grid-cols-1 md:grid-cols-12 gap-4">
                      <div className="md:col-span-5">
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1.5">
                          Filial no Horus (FILIAL_GERAL) *
                        </label>
                        <select
                          value={selectedHorusBranch ? selectedHorusKey : ''}
                          onChange={(e) => handleSelectHorusBranch(e.target.value)}
                          className="w-full px-3 py-2.5 text-[13px] rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        >
                          <option value="">Selecione a filial oficial do Horus...</option>
                          {horusCatalog.map((hb) => {
                            const k = branchKey(hb.cod_empresa, hb.cod_filial);
                            const alreadyUsed = usedKeysByOtherBranches.has(k);
                            return (
                              <option key={k} value={k}>
                                Emp {hb.cod_empresa} • Fil {hb.cod_filial} — {hb.nome}
                                {hb.cnpj ? ` (${hb.cnpj})` : ''}
                                {alreadyUsed ? ' [Já cadastrada]' : ''}
                              </option>
                            );
                          })}
                        </select>
                        {!selectedHorusBranch && codEmpresa && codFilial && (
                          <p className="text-xs text-amber-600 dark:text-amber-400 mt-1">
                            Código atual (Emp {codEmpresa} / Fil {codFilial}) não localizado no Horus. Selecione a filial correta acima.
                          </p>
                        )}
                      </div>

                      <div className="md:col-span-4">
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1.5">
                          Nome de Exibição no Cronuz *
                        </label>
                        <input
                          type="text"
                          value={nome}
                          onChange={(e) => setNome(e.target.value)}
                          placeholder="Ex: Paisagem Country (SUL)"
                          className="w-full px-3 py-2.5 text-[13px] rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        />
                      </div>

                      <div className="md:col-span-3">
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1.5">
                          CNPJ (Máscara e Validação)
                        </label>
                        <input
                          type="text"
                          inputMode="numeric"
                          maxLength={18}
                          value={cnpj}
                          onChange={(e) => setCnpj(formatCnpjMask(e.target.value))}
                          placeholder="00.000.000/0000-00"
                          className={`w-full px-3 py-2.5 text-[13px] font-mono rounded-xl border bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 ${
                            formCnpjHasInput && !formCnpjIsValid
                              ? 'border-rose-400 dark:border-rose-600 focus:ring-rose-500'
                              : formCnpjDiffersFromHorus
                              ? 'border-amber-400 dark:border-amber-600 focus:ring-amber-500'
                              : 'border-slate-300 dark:border-slate-700 focus:ring-indigo-500'
                          }`}
                        />
                        {formCnpjHasInput && !formCnpjIsValid && (
                          <p className="text-xs text-rose-600 dark:text-rose-400 font-semibold mt-1">
                            CNPJ inválido (verifique os 14 dígitos e o DV).
                          </p>
                        )}
                        {formCnpjDiffersFromHorus && selectedHorusBranch?.cnpj && (
                          <button
                            type="button"
                            onClick={() => setCnpj(formatCnpjMask(selectedHorusBranch.cnpj))}
                            className="mt-1 text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline cursor-pointer text-left"
                          >
                            Usar CNPJ oficial do Horus ({selectedHorusBranch.cnpj})
                          </button>
                        )}
                      </div>
                    </div>

                    {/* Linha 2: Seleção Múltipla de Locais de Estoque Direto do Horus */}
                    <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-4 space-y-3">
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div>
                          <label className="block text-xs font-bold text-slate-700 dark:text-slate-200 uppercase">
                            Locais de Estoque Ativos para Visualização (Direto do Horus)
                          </label>
                          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                            Marque quais locais de estoque desta filial serão utilizados na Análise de Itens, Pedidos de Compra e Relatórios.
                          </p>
                        </div>

                        {selectedHorusBranch && selectedHorusBranch.locals.length > 0 && (
                          <div className="flex flex-wrap items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => selectOnlyVendaDisponivelLocals()}
                              className="px-2.5 py-1 text-xs font-semibold rounded-lg bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 hover:bg-emerald-100 dark:hover:bg-emerald-900/50 transition cursor-pointer"
                            >
                              Marcar Venda Disponível
                            </button>
                            <button
                              type="button"
                              onClick={() => selectAllBranchLocals()}
                              className="px-2.5 py-1 text-xs font-semibold rounded-lg bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
                            >
                              Marcar Todos
                            </button>
                            <button
                              type="button"
                              onClick={() => syncLocaisState([])}
                              className="px-2.5 py-1 text-xs font-semibold rounded-lg bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
                            >
                              Limpar
                            </button>
                          </div>
                        )}
                      </div>

                      {!selectedHorusBranch ? (
                        <div className="py-4 text-center text-[13px] text-slate-500 dark:text-slate-400">
                          Selecione uma filial do Horus acima para carregar automaticamente seus locais de estoque.
                        </div>
                      ) : selectedHorusBranch.locals.length === 0 ? (
                        <div className="py-3 text-[13px] text-slate-500 dark:text-slate-400">
                          Nenhum local ativo cadastrado em <code className="font-mono">LOCAL_ESTOQUE</code> para esta filial no Horus.
                        </div>
                      ) : (
                        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
                          {selectedHorusBranch.locals.map((loc) => {
                            const code = normCode(loc.cod_local);
                            const checked = selectedLocais.includes(code);
                            const isVenda = loc.is_venda_disponivel !== false;
                            return (
                              <button
                                key={code}
                                type="button"
                                onClick={() => toggleHorusLocal(code)}
                                className={`flex items-start justify-between gap-2.5 p-3 rounded-xl border text-left transition cursor-pointer ${
                                  checked
                                    ? 'border-indigo-500 dark:border-indigo-500 bg-indigo-50/80 dark:bg-indigo-950/50 shadow-xs'
                                    : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:border-slate-300 dark:hover:border-slate-700'
                                }`}
                              >
                                <div className="flex items-start gap-2.5 min-w-0">
                                  <span
                                    className={`mt-0.5 h-4 w-4 rounded flex items-center justify-center shrink-0 border transition ${
                                      checked
                                        ? 'bg-indigo-600 border-indigo-600 text-white'
                                        : 'border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-950'
                                    }`}
                                  >
                                    {checked && <Check className="h-3 w-3 stroke-[3]" />}
                                  </span>
                                  <div className="min-w-0">
                                    <div className="text-[13px] font-semibold text-slate-900 dark:text-white truncate">
                                      <span className="font-mono font-bold text-indigo-700 dark:text-indigo-300">
                                        #{code}
                                      </span>{' '}
                                      — {loc.nom_local}
                                    </div>
                                    <div className="mt-1 flex flex-wrap items-center gap-1.5">
                                      <span
                                        className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold ${
                                          isVenda
                                            ? 'bg-emerald-100/80 dark:bg-emerald-950/70 text-emerald-800 dark:text-emerald-300'
                                            : 'bg-amber-100/80 dark:bg-amber-950/70 text-amber-800 dark:text-amber-300'
                                        }`}
                                      >
                                        {loc.tipo_label || (isVenda ? 'Venda Disponível' : 'Armazenagem / Avaria')}
                                      </span>
                                    </div>
                                  </div>
                                </div>
                              </button>
                            );
                          })}
                        </div>
                      )}

                      {/* Resumo do vínculo selecionado */}
                      <div className="pt-2 border-t border-slate-200/70 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2 text-[13px]">
                        <div className="flex items-center gap-2 font-mono font-semibold text-indigo-800 dark:text-indigo-200">
                          <MapPin className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400" />
                          {codEmpresa && codFilial ? (
                            <span>
                              Emp {codEmpresa} • Fil {codFilial} •{' '}
                              {selectedLocais.length > 0
                                ? `Locais ativos: ${selectedLocais.join(', ')}`
                                : 'Todos os locais da filial'}
                            </span>
                          ) : (
                            <span className="font-sans font-normal text-slate-500">Aguardando seleção da filial</span>
                          )}
                        </div>
                        {selectedHorusBranch && (
                          <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">
                            {selectedLocais.length} de {selectedHorusBranch.locals.length} local(is) marcado(s)
                          </span>
                        )}
                      </div>
                    </div>
                  </>
                ) : (
                  <div className="space-y-4">
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-4">
                      <div className="sm:col-span-2">
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1">
                          Nome Fantasia *
                        </label>
                        <input
                          type="text"
                          value={nome}
                          onChange={(e) => setNome(e.target.value)}
                          placeholder="Ex: Matriz Porto Alegre"
                          className="w-full px-3 py-2 text-[13px] rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1">
                          CNPJ
                        </label>
                        <input
                          type="text"
                          inputMode="numeric"
                          maxLength={18}
                          value={cnpj}
                          onChange={(e) => setCnpj(formatCnpjMask(e.target.value))}
                          placeholder="00.000.000/0000-00"
                          className={`w-full px-3 py-2 text-[13px] font-mono rounded-xl border bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 ${
                            formCnpjHasInput && !formCnpjIsValid
                              ? 'border-rose-400 dark:border-rose-600 focus:ring-rose-500'
                              : 'border-slate-300 dark:border-slate-700 focus:ring-indigo-500'
                          }`}
                        />
                        {formCnpjHasInput && !formCnpjIsValid && (
                          <p className="text-xs text-rose-600 dark:text-rose-400 font-semibold mt-1">
                            CNPJ inválido.
                          </p>
                        )}
                      </div>
                      <div>
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1">
                          Cód. Empresa *
                        </label>
                        <input
                          type="text"
                          value={codEmpresa}
                          onChange={(e) => setCodEmpresa(e.target.value)}
                          placeholder="Ex: 1"
                          className="w-full px-3 py-2 text-[13px] font-mono rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1">
                          Cód. Filial *
                        </label>
                        <input
                          type="text"
                          value={codFilial}
                          onChange={(e) => setCodFilial(e.target.value)}
                          placeholder="Ex: 2"
                          className="w-full px-3 py-2 text-[13px] font-mono rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1">
                          Locais Ativos (IDs)
                        </label>
                        <input
                          type="text"
                          value={manualLocaisText}
                          onChange={(e) => handleManualLocaisChange(e.target.value)}
                          placeholder="Ex: 162, 168"
                          className="w-full px-3 py-2 text-[13px] font-mono rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        />
                      </div>
                    </div>
                  </div>
                )}

                <div className="flex justify-end gap-3 border-t border-slate-100 dark:border-slate-800 pt-4">
                  <button
                    type="button"
                    onClick={closeForm}
                    className="px-4 py-2 text-[13px] font-semibold text-slate-600 dark:text-slate-300 bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 rounded-xl transition cursor-pointer"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={submitting || (formCnpjHasInput && !formCnpjIsValid)}
                    className="px-4 py-2 text-[13px] font-semibold text-white bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 rounded-xl transition flex items-center gap-2 cursor-pointer"
                  >
                    {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                    {editingId !== null ? 'Salvar Alterações' : 'Cadastrar Filial'}
                  </button>
                </div>
              </form>
            </motion.div>
          )}
        </AnimatePresence>

        {/* List Table */}
        <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
          {loading ? (
            <div className="flex h-48 items-center justify-center">
              <Loader2 className="h-8 w-8 animate-spin text-indigo-500" />
            </div>
          ) : branches.length === 0 ? (
            <div className="p-12 text-center">
              <Building className="h-12 w-12 mx-auto text-slate-300 dark:text-slate-700 mb-3" />
              <p className="text-sm text-slate-600 dark:text-slate-300 font-semibold">
                Nenhuma filial cadastrada.
              </p>
              <p className="text-xs text-slate-400 mt-1">
                Clique em &ldquo;Cadastrar Filial&rdquo; no topo para começar.
              </p>
            </div>
          ) : (
            <table className="min-w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40 text-slate-600 dark:text-slate-400 font-bold text-xs uppercase">
                  <th className="px-4 sm:px-5 py-3.5">Filial</th>
                  <th className="px-4 sm:px-5 py-3.5">CNPJ</th>
                  <th className="px-4 sm:px-5 py-3.5">Empresa / Filial</th>
                  <th className="px-4 sm:px-5 py-3.5">Locais de Estoque Ativos</th>
                  {horusSqlEnabled && horusCatalog.length > 0 && (
                    <th className="px-4 sm:px-5 py-3.5">Validação Horus</th>
                  )}
                  <th className="px-4 sm:px-5 py-3.5 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 text-[13px]">
                {branches.map((branch) => {
                  const diag = branchDiagnostics.get(branch.id);
                  const hasIssues = Boolean(diag && diag.issues.length > 0);
                  const isBeingEdited = editingId === branch.id && isFormOpen;
                  const resolvedLocals = diag?.resolvedLocals || [];
                  const cnpjInvalid = Boolean(branch.cnpj && branch.cnpj.trim() && !isValidCnpj(branch.cnpj));
                  return (
                    <tr
                      key={branch.id}
                      className={`transition-colors ${
                        isBeingEdited
                          ? 'bg-indigo-50/70 dark:bg-indigo-950/40'
                          : hasIssues
                          ? 'bg-rose-50/40 dark:bg-rose-950/20 hover:bg-rose-50/70 dark:hover:bg-rose-950/30'
                          : 'hover:bg-slate-50/60 dark:hover:bg-slate-800/30'
                      }`}
                    >
                      <td className="px-4 sm:px-5 py-3.5 font-semibold text-slate-800 dark:text-slate-200 whitespace-nowrap">
                        {branch.nome}
                      </td>
                      <td
                        className={`px-4 sm:px-5 py-3.5 font-mono whitespace-nowrap ${
                          cnpjInvalid
                            ? 'text-rose-600 dark:text-rose-400 font-bold'
                            : 'text-slate-600 dark:text-slate-400'
                        }`}
                      >
                        {formatCnpjDisplay(branch.cnpj)}
                      </td>
                      <td className="px-4 sm:px-5 py-3.5 font-mono font-bold text-indigo-600 dark:text-indigo-400 whitespace-nowrap">
                        Emp {branch.cod_empresa} • Fil {branch.cod_filial}
                      </td>
                      <td className="px-4 sm:px-5 py-3.5">
                        {resolvedLocals.length > 0 ? (
                          <div className="flex flex-wrap items-center gap-1.5">
                            {resolvedLocals.map((loc) => (
                              <span
                                key={loc.code}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-xs font-medium bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-slate-700"
                              >
                                <span className="font-mono font-bold text-amber-700 dark:text-amber-400">
                                  {loc.code}
                                </span>
                                {loc.name && (
                                  <span className="text-slate-500 dark:text-slate-400">
                                    — {loc.name}
                                  </span>
                                )}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <span className="text-slate-400">Todos (Venda Disponível)</span>
                        )}
                      </td>
                      {horusSqlEnabled && horusCatalog.length > 0 && (
                        <td className="px-4 sm:px-5 py-3.5">
                          {hasIssues ? (
                            <div className="space-y-1">
                              {diag!.issues.map((msg, i) => (
                                <span
                                  key={i}
                                  className="inline-flex items-center gap-1 px-2 py-0.5 mr-1 rounded-full text-xs font-semibold bg-rose-100 dark:bg-rose-950/60 text-rose-700 dark:text-rose-300"
                                >
                                  <AlertTriangle className="h-3 w-3 shrink-0" />
                                  {msg}
                                </span>
                              ))}
                              {diag?.suggestedHorus && (
                                <p className="text-xs text-indigo-700 dark:text-indigo-300 font-medium">
                                  Sugestão pelo CNPJ: Emp {diag.suggestedHorus.cod_empresa} / Fil {diag.suggestedHorus.cod_filial} ({diag.suggestedHorus.nome})
                                </p>
                              )}
                            </div>
                          ) : (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-100 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300">
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              Sincronizada
                            </span>
                          )}
                        </td>
                      )}
                      <td className="px-4 sm:px-5 py-3.5 text-right whitespace-nowrap">
                        <div className="flex justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => startEdit(branch)}
                            className="p-2 text-slate-500 hover:text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-500/10 rounded-lg transition cursor-pointer"
                            title="Editar filial e locais ativos"
                          >
                            <Edit2 className="h-4 w-4" />
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              if (confirm(`Tem certeza que deseja desativar a filial "${branch.nome}"?`)) {
                                handleDelete(branch.id);
                              }
                            }}
                            disabled={deletingId === branch.id}
                            className="p-2 text-slate-400 hover:text-rose-500 hover:bg-rose-50 dark:hover:bg-rose-500/10 rounded-lg transition disabled:opacity-30 cursor-pointer"
                            title="Desativar filial"
                          >
                            {deletingId === branch.id ? (
                              <Loader2 className="h-4 w-4 animate-spin text-rose-500" />
                            ) : (
                              <Trash2 className="h-4 w-4" />
                            )}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
