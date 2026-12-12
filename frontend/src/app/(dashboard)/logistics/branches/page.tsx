'use client';

import { useState, useEffect, useMemo } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  AlertTriangle,
  Building,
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
  active: boolean;
};

type HorusLocalOption = {
  cod_local: string;
  nom_local: string;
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
  const [codLocal, setCodLocal] = useState('');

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
      if (hb.cnpj_digits.length === 14) {
        map.set(hb.cnpj_digits, hb);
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

  // Audit each registered branch against Horus Direct
  const branchDiagnostics = useMemo(() => {
    const diag = new Map<number, { issues: string[]; localName: string | null; suggestedHorus?: HorusBranchOption }>();
    if (!horusSqlEnabled || horusCatalog.length === 0) return diag;

    for (const b of branches) {
      const issues: string[] = [];
      const k = branchKey(b.cod_empresa, b.cod_filial);
      const hb = horusByKey.get(k);
      const bDigits = onlyDigits(b.cnpj);
      let localName: string | null = null;
      let suggestedHorus: HorusBranchOption | undefined;

      if ((activeKeyCounts.get(k) || 0) > 1) {
        issues.push('Empresa/Filial duplicada');
      }

      if (!hb) {
        issues.push('Empresa/Filial não encontrada no Horus');
      } else {
        if (bDigits.length === 14 && hb.cnpj_digits.length === 14 && bDigits !== hb.cnpj_digits) {
          issues.push(`CNPJ diverge do Horus (Emp ${hb.cod_empresa}/Fil ${hb.cod_filial} é ${hb.nome})`);
          suggestedHorus = horusByCnpj.get(bDigits);
        }
        const locNorm = normCode(b.cod_local);
        if (locNorm) {
          const foundLoc = hb.locals.find((l) => normCode(l.cod_local) === locNorm);
          if (foundLoc) {
            localName = foundLoc.nom_local;
          } else {
            issues.push(`Local ${locNorm} não pertence à Filial ${hb.cod_filial}`);
          }
        }
      }

      diag.set(b.id, { issues, localName, suggestedHorus });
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

  function resetForm() {
    setEditingId(null);
    setNome('');
    setCnpj('');
    setCodEmpresa('');
    setCodFilial('');
    setCodLocal('');
    setManualMode(false);
  }

  function openCreateForm() {
    resetForm();
    setIsFormOpen(true);
  }

  function startEdit(branch: Branch) {
    setEditingId(branch.id);
    setNome(branch.nome);
    setCnpj(branch.cnpj || '');
    setCodEmpresa(normCode(branch.cod_empresa));
    setCodFilial(normCode(branch.cod_filial));
    setCodLocal(normCode(branch.cod_local));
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
      setCodLocal('');
      return;
    }
    const hb = horusByKey.get(key);
    if (!hb) return;

    const prevHorus = selectedHorusBranch;
    setCodEmpresa(hb.cod_empresa);
    setCodFilial(hb.cod_filial);
    setCnpj(hb.cnpj || '');

    // Preenche o nome automaticamente se estiver criando, vazio ou igual ao nome anterior do Horus
    if (editingId === null || !nome.trim() || (prevHorus && nome.trim() === prevHorus.nome)) {
      setNome(hb.nome);
    }

    // Valida se o local atual existe na nova filial; se não, ajusta automaticamente
    const currentLoc = normCode(codLocal);
    const stillValid = currentLoc && hb.locals.some((l) => normCode(l.cod_local) === currentLoc);
    if (!stillValid) {
      if (hb.locals.length === 1) {
        setCodLocal(hb.locals[0].cod_local);
      } else {
        setCodLocal('');
      }
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!nome.trim() || !codEmpresa.trim() || !codFilial.trim()) {
      toast.error('Selecione ou preencha os campos obrigatórios (Nome, Empresa e Filial).');
      return;
    }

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
          cnpj: cnpj.trim() || null,
          cod_empresa: codEmpresa.trim(),
          cod_filial: codFilial.trim(),
          cod_local: codLocal.trim() || null,
          ...(isEdit ? {} : { active: true }),
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        toast.error(err?.detail || (isEdit ? 'Erro ao atualizar filial.' : 'Erro ao cadastrar filial.'));
        return;
      }
      toast.success(isEdit ? 'Filial atualizada com sucesso!' : 'Filial cadastrada com sucesso!');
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
              ? 'Selecione diretamente a Filial e o Local de Estoque do Horus para evitar divergências nos relatórios e compras.'
              : 'Cadastre as filiais físicas para integrar com os códigos correspondentes no ERP Horus.'}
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
                  ? '1 filial cadastrada apresenta divergência em relação ao Horus Direct'
                  : `${totalBranchesWithIssues} filiais cadastradas apresentam divergência em relação ao Horus Direct`}
              </p>
              <p className="mt-0.5 text-xs">
                Clique em <strong>Editar</strong> na linha sinalizada abaixo para vincular a Filial e o Local de Estoque corretos direto do Horus.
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
                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                      {/* Seletor de Filial do Horus */}
                      <div>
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

                      {/* Seletor de Local de Estoque do Horus */}
                      <div>
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1.5">
                          Local de Estoque no Horus (LOCAL_ESTOQUE)
                        </label>
                        <select
                          value={codLocal}
                          onChange={(e) => setCodLocal(e.target.value)}
                          disabled={!selectedHorusBranch}
                          className="w-full px-3 py-2.5 text-[13px] rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500 disabled:opacity-50"
                        >
                          <option value="">
                            {selectedHorusBranch
                              ? 'Todos os locais da filial (sem filtro de local)'
                              : 'Selecione primeiro a filial acima...'}
                          </option>
                          {(selectedHorusBranch?.locals || []).map((loc) => (
                            <option key={loc.cod_local} value={loc.cod_local}>
                              Local {loc.cod_local} — {loc.nom_local}
                            </option>
                          ))}
                        </select>
                        {selectedHorusBranch && selectedHorusBranch.locals.length === 0 && (
                          <p className="text-xs text-slate-500 mt-1">
                            Nenhum local específico cadastrado em LOCAL_ESTOQUE para esta filial.
                          </p>
                        )}
                      </div>
                    </div>

                    {/* Nome amigável + CNPJ + Resumo dos códigos */}
                    <div className="grid grid-cols-1 md:grid-cols-12 gap-4">
                      <div className="md:col-span-5">
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1.5">
                          Nome de Exibição no Cronuz *
                        </label>
                        <input
                          type="text"
                          value={nome}
                          onChange={(e) => setNome(e.target.value)}
                          placeholder="Ex: Paisagem Country (SUL)"
                          className="w-full px-3 py-2 text-[13px] rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        />
                      </div>

                      <div className="md:col-span-3">
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1.5">
                          CNPJ (Horus)
                        </label>
                        <input
                          type="text"
                          value={cnpj}
                          onChange={(e) => setCnpj(e.target.value)}
                          placeholder="00.000.000/0000-00"
                          className="w-full px-3 py-2 text-[13px] font-mono rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        />
                      </div>

                      <div className="md:col-span-4 flex flex-col justify-end">
                        <label className="block text-xs font-bold text-slate-600 dark:text-slate-300 uppercase mb-1.5">
                          Vínculo Horus Selecionado
                        </label>
                        <div className="px-3 py-2 rounded-xl border border-indigo-200 dark:border-indigo-900 bg-indigo-50/70 dark:bg-indigo-950/40 text-[13px] font-mono font-semibold text-indigo-800 dark:text-indigo-200 flex items-center gap-2">
                          <MapPin className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400" />
                          {codEmpresa && codFilial ? (
                            <span>
                              Emp {codEmpresa} • Fil {codFilial} • Loc {codLocal || 'Todos'}
                            </span>
                          ) : (
                            <span className="font-sans font-normal text-slate-500">
                              Aguardando seleção
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  </>
                ) : (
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
                        value={cnpj}
                        onChange={(e) => setCnpj(e.target.value)}
                        placeholder="00.000.000/0000-00"
                        className="w-full px-3 py-2 text-[13px] font-mono rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      />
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
                        Cód. Local Estoque
                      </label>
                      <input
                        type="text"
                        value={codLocal}
                        onChange={(e) => setCodLocal(e.target.value)}
                        placeholder="Ex: 9"
                        className="w-full px-3 py-2 text-[13px] font-mono rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      />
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
                    disabled={submitting}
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
                  <th className="px-4 sm:px-5 py-3.5">Local de Estoque</th>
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
                      <td className="px-4 sm:px-5 py-3.5 font-mono text-slate-600 dark:text-slate-400 whitespace-nowrap">
                        {branch.cnpj || '—'}
                      </td>
                      <td className="px-4 sm:px-5 py-3.5 font-mono font-bold text-indigo-600 dark:text-indigo-400 whitespace-nowrap">
                        Emp {branch.cod_empresa} • Fil {branch.cod_filial}
                      </td>
                      <td className="px-4 sm:px-5 py-3.5 whitespace-nowrap">
                        {branch.cod_local ? (
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono font-bold text-amber-700 dark:text-amber-400">
                              {branch.cod_local}
                            </span>
                            {diag?.localName && (
                              <span className="text-xs text-slate-500 dark:text-slate-400">
                                — {diag.localName}
                              </span>
                            )}
                          </div>
                        ) : (
                          <span className="text-slate-400">Todos</span>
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
                            title="Editar filial"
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
