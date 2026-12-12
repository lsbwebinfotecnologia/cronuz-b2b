'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Calculator,
  Copy,
  History,
  Loader2,
  Phone,
  Save,
  Store,
  Target,
  User,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken } from '@/lib/auth';
import { CurrencyInput } from '@/components/CurrencyInput';
import { fmtBRL, GoalsResponse, LocalGoalItem } from './types';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

interface GoalsModalProps {
  open: boolean;
  onClose: () => void;
  initialYearMonth: string;
  companyId?: number | null;
  onSaved: () => void;
}

export function GoalsModal({
  open,
  onClose,
  initialYearMonth,
  companyId,
  onSaved,
}: GoalsModalProps) {
  const [yearMonth, setYearMonth] = useState(initialYearMonth);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [copying, setCopying] = useState(false);
  const [canEditGlobal, setCanEditGlobal] = useState(true);
  const [globalGoal, setGlobalGoal] = useState<number>(0);
  const [globalNotes, setGlobalNotes] = useState<string>('');
  const [globalAudit, setGlobalAudit] = useState<{
    updated_by_name?: string | null;
    updated_at?: string | null;
    history?: { at: string; user_name: string; old_goal: number; new_goal: number }[];
  }>({});
  const [showHistory, setShowHistory] = useState(false);
  const [locals, setLocals] = useState<LocalGoalItem[]>([]);

  useEffect(() => {
    if (open && initialYearMonth) {
      setYearMonth(initialYearMonth);
    }
  }, [open, initialYearMonth]);

  const loadGoals = useCallback(
    async (ym: string) => {
      setLoading(true);
      try {
        const token = getToken();
        const qs = new URLSearchParams({ year_month: ym });
        if (companyId) qs.set('company_id', String(companyId));
        const res = await fetch(`${API_URL}/horus-direct/sales-dashboard/goals?${qs.toString()}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        const data: GoalsResponse = await res.json();
        if (!res.ok) {
          throw new Error((data as any)?.detail || 'Erro ao carregar metas.');
        }
        setCanEditGlobal(Boolean(data.can_edit_global_goal));
        setGlobalGoal(Number(data.global_goal?.goal_amount || 0));
        setGlobalNotes(data.global_goal?.notes || '');
        setGlobalAudit({
          updated_by_name: data.global_goal?.updated_by_name,
          updated_at: data.global_goal?.updated_at,
          history: data.global_goal?.history || [],
        });
        setLocals(
          (data.locals || []).map((l) => ({
            ...l,
            goal_amount: Number(l.goal_amount || 0),
            responsible_name: l.responsible_name || '',
            responsible_whatsapp: l.responsible_whatsapp || '',
            notes: l.notes || '',
          }))
        );
      } catch (err: any) {
        toast.error(err?.message || 'Não foi possível carregar as metas.');
      } finally {
        setLoading(false);
      }
    },
    [companyId]
  );

  useEffect(() => {
    if (open && yearMonth) {
      loadGoals(yearMonth);
    }
  }, [open, yearMonth, loadGoals]);

  const sumLocals = useMemo(
    () => locals.reduce((acc, l) => acc + Number(l.goal_amount || 0), 0),
    [locals]
  );

  const updateLocal = (key: string, patch: Partial<LocalGoalItem>) => {
    setLocals((prev) => prev.map((l) => (l.key === key ? { ...l, ...patch } : l)));
  };

  const handleCopyPrevious = async (multiplier: number) => {
    setCopying(true);
    try {
      const token = getToken();
      const qs = new URLSearchParams();
      if (companyId) qs.set('company_id', String(companyId));
      const res = await fetch(
        `${API_URL}/horus-direct/sales-dashboard/goals/copy-previous?${qs.toString()}`,
        {
          method: 'POST',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            target_year_month: yearMonth,
            multiplier,
          }),
        }
      );
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data?.detail || 'Erro ao copiar metas do mês anterior.');
      }
      toast.success(data?.message || 'Metas copiadas com sucesso!');
      await loadGoals(yearMonth);
      onSaved();
    } catch (err: any) {
      toast.error(err?.message || 'Não foi possível copiar metas do mês anterior.');
    } finally {
      setCopying(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const token = getToken();
      const qs = new URLSearchParams();
      if (companyId) qs.set('company_id', String(companyId));
      const bodyPayload: any = {
        year_month: yearMonth,
        locals: locals.map((l) => ({
          cod_empresa: l.cod_empresa,
          cod_filial: l.cod_filial,
          cod_local: l.cod_local,
          local_label: l.local_label,
          goal_amount: Number(l.goal_amount || 0),
          responsible_name: l.responsible_name?.trim() || null,
          responsible_whatsapp: l.responsible_whatsapp?.trim() || null,
          notes: l.notes?.trim() || null,
        })),
      };
      if (canEditGlobal) {
        bodyPayload.global_goal_amount = Number(globalGoal || 0);
        bodyPayload.global_notes = globalNotes?.trim() || null;
      }

      const res = await fetch(`${API_URL}/horus-direct/sales-dashboard/goals?${qs.toString()}`, {
        method: 'PUT',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(bodyPayload),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data?.detail || 'Erro ao salvar metas.');
      }
      toast.success(data?.message || 'Metas salvas com sucesso!');
      onSaved();
      onClose();
    } catch (err: any) {
      toast.error(err?.message || 'Falha ao salvar metas.');
    } finally {
      setSaving(false);
    }
  };

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-slate-950/60 backdrop-blur-xs p-0 sm:p-4">
      <div className="w-full max-w-3xl max-h-[92vh] flex flex-col rounded-t-2xl sm:rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-4 sm:px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 bg-slate-50/70 dark:bg-slate-900">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-indigo-100 dark:bg-indigo-500/20 text-indigo-600 dark:text-indigo-400 flex items-center justify-center shrink-0">
              <Target className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                Metas Mensais &amp; Responsáveis
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Defina a meta geral da rede, a meta de cada loja e o WhatsApp do gerente.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-2 rounded-xl text-slate-500 hover:bg-slate-200/70 dark:hover:bg-slate-800 cursor-pointer"
            aria-label="Fechar modal de metas"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Competência + Copiar mês anterior */}
        <div className="px-4 sm:px-6 py-3 border-b border-slate-100 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-white dark:bg-slate-900">
          <div className="flex items-center gap-2.5">
            <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">
              Mês de referência:
            </label>
            <input
              type="month"
              value={yearMonth}
              onChange={(e) => setYearMonth(e.target.value)}
              className="px-3 py-1.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] font-semibold text-slate-900 dark:text-white"
            />
          </div>

          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="text-xs text-slate-500 dark:text-slate-400 mr-1">
              Copiar mês anterior:
            </span>
            {[
              { label: 'Igual', mult: 1.0 },
              { label: '+5%', mult: 1.05 },
              { label: '+10%', mult: 1.1 },
            ].map((opt) => (
              <button
                key={opt.label}
                type="button"
                disabled={copying || loading}
                onClick={() => handleCopyPrevious(opt.mult)}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 hover:bg-indigo-50 dark:hover:bg-indigo-500/15 hover:border-indigo-300 text-xs font-semibold text-slate-700 dark:text-slate-200 transition-colors cursor-pointer disabled:opacity-50"
              >
                <Copy className="w-3.5 h-3.5" />
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        {/* Corpo rolável */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-5">
          {loading ? (
            <div className="py-12 flex flex-col items-center justify-center gap-2 text-slate-500">
              <Loader2 className="w-6 h-6 animate-spin text-indigo-600" />
              <span className="text-sm">Carregando metas e locais de estoque...</span>
            </div>
          ) : (
            <>
              {/* Meta Geral da Rede */}
              <div className="rounded-2xl border border-indigo-200 dark:border-indigo-500/30 bg-indigo-50/50 dark:bg-indigo-950/20 p-4 space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-bold text-indigo-950 dark:text-indigo-200">
                      Meta Geral da Rede ({yearMonth})
                    </h3>
                    <p className="text-xs text-indigo-800/75 dark:text-indigo-300/80">
                      Se ficar zerada, o painel usa automaticamente a soma das metas das lojas abaixo.
                    </p>
                  </div>
                  {canEditGlobal && sumLocals > 0 && (
                    <button
                      type="button"
                      onClick={() => setGlobalGoal(Number(sumLocals.toFixed(2)))}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white dark:bg-slate-800 border border-indigo-200 dark:border-indigo-500/40 text-xs font-semibold text-indigo-700 dark:text-indigo-300 hover:bg-indigo-50 cursor-pointer self-start"
                    >
                      <Calculator className="w-3.5 h-3.5" />
                      Usar soma das lojas ({fmtBRL(sumLocals)})
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                      Valor da Meta Geral (R$)
                    </label>
                    <CurrencyInput
                      value={globalGoal}
                      onChangeValue={setGlobalGoal}
                      prefixStr="R$ "
                      disabled={!canEditGlobal}
                      className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm font-bold text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500 outline-none disabled:opacity-60"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">
                      Observação / Foco do mês (opcional)
                    </label>
                    <input
                      type="text"
                      value={globalNotes}
                      onChange={(e) => setGlobalNotes(e.target.value)}
                      disabled={!canEditGlobal}
                      placeholder="Ex: Campanha Volta às Aulas / Natal"
                      className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-[13px] text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500 outline-none disabled:opacity-60"
                    />
                  </div>
                </div>

                {globalAudit.updated_by_name && (
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs text-slate-600 dark:text-slate-400">
                    <span>
                      Última atualização por <strong>{globalAudit.updated_by_name}</strong>
                      {globalAudit.updated_at
                        ? ` em ${new Date(globalAudit.updated_at).toLocaleString('pt-BR')}`
                        : ''}
                    </span>
                    {globalAudit.history && globalAudit.history.length > 1 && (
                      <button
                        type="button"
                        onClick={() => setShowHistory((v) => !v)}
                        className="inline-flex items-center gap-1 text-indigo-600 dark:text-indigo-400 font-semibold hover:underline cursor-pointer"
                      >
                        <History className="w-3.5 h-3.5" />
                        {showHistory ? 'Ocultar histórico' : `Histórico (${globalAudit.history.length})`}
                      </button>
                    )}
                  </div>
                )}

                {showHistory && globalAudit.history && globalAudit.history.length > 0 && (
                  <div className="rounded-xl bg-white/80 dark:bg-slate-900/70 border border-indigo-100 dark:border-slate-800 p-2.5 space-y-1.5 max-h-36 overflow-y-auto">
                    {globalAudit.history.map((h, i) => (
                      <div key={i} className="flex items-center justify-between gap-2 text-xs text-slate-600 dark:text-slate-300">
                        <span>
                          <strong>{h.user_name}</strong>: {fmtBRL(h.old_goal)} →{' '}
                          <strong className="text-indigo-700 dark:text-indigo-300">{fmtBRL(h.new_goal)}</strong>
                        </span>
                        <span className="text-slate-400 font-mono">
                          {new Date(h.at).toLocaleString('pt-BR')}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Metas por Local de Estoque (Lojas) */}
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2">
                    <Store className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                    Metas por Local de Estoque / Loja ({locals.length})
                  </h3>
                  <span className="text-xs font-semibold text-slate-600 dark:text-slate-300">
                    Soma das lojas: <strong className="text-indigo-600 dark:text-indigo-400">{fmtBRL(sumLocals)}</strong>
                  </span>
                </div>

                {locals.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 p-6 text-center text-sm text-slate-500">
                    Nenhum local de estoque encontrado para as filiais liberadas.
                  </div>
                ) : (
                  <div className="space-y-3">
                    {locals.map((loc) => (
                      <div
                        key={loc.key}
                        className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/40 p-3.5 space-y-2.5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div>
                            <p className="text-sm font-bold text-slate-900 dark:text-white">
                              {loc.local_label}
                            </p>
                            <p className="text-xs text-slate-500 dark:text-slate-400">
                              {loc.filial_nome} · Local #{loc.cod_local}
                            </p>
                          </div>
                          {loc.updated_by_name && (
                            <span className="text-xs text-slate-500 dark:text-slate-400">
                              Editado por {loc.updated_by_name}
                            </span>
                          )}
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                          <div>
                            <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">
                              Meta da Loja (R$)
                            </label>
                            <CurrencyInput
                              value={loc.goal_amount}
                              onChangeValue={(v) => updateLocal(loc.key, { goal_amount: v })}
                              prefixStr="R$ "
                              className="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-bold text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500 outline-none"
                            />
                          </div>

                          <div>
                            <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">
                              Responsável / Gerente
                            </label>
                            <div className="relative">
                              <User className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                              <input
                                type="text"
                                value={loc.responsible_name}
                                onChange={(e) =>
                                  updateLocal(loc.key, { responsible_name: e.target.value })
                                }
                                placeholder="Ex: Carla Silva"
                                className="w-full pl-8 pr-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500 outline-none"
                              />
                            </div>
                          </div>

                          <div>
                            <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">
                              WhatsApp (c/ DDD)
                            </label>
                            <div className="relative">
                              <Phone className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                              <input
                                type="tel"
                                value={loc.responsible_whatsapp}
                                onChange={(e) =>
                                  updateLocal(loc.key, { responsible_whatsapp: e.target.value })
                                }
                                placeholder="Ex: 11999998888"
                                className="w-full pl-8 pr-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-[13px] font-mono text-slate-900 dark:text-white focus:ring-2 focus:ring-indigo-500 outline-none"
                              />
                            </div>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </div>

        {/* Footer */}
        <div className="px-4 sm:px-6 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="text-xs text-slate-600 dark:text-slate-300">
            Meta efetiva da rede:{' '}
            <strong className="text-sm text-indigo-700 dark:text-indigo-300">
              {fmtBRL(globalGoal > 0 ? globalGoal : sumLocals)}
            </strong>
          </div>
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-[13px] font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="button"
              disabled={saving || loading}
              onClick={handleSave}
              className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-semibold shadow-sm cursor-pointer disabled:opacity-50"
            >
              {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
              Salvar Metas
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
