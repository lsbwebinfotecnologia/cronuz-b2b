'use client';

import { useState, useEffect, useCallback } from 'react';
import { ShieldCheck, Lock, Eye, EyeOff, Save, Loader2, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { getToken } from '@/lib/auth';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

interface CommercialSupervisorPasswordCardProps {
  companyId?: number | null;
  compact?: boolean;
}

export function CommercialSupervisorPasswordCard({
  companyId,
  compact = false,
}: CommercialSupervisorPasswordCardProps) {
  const [configured, setConfigured] = useState<boolean>(false);
  const [loadingStatus, setLoadingStatus] = useState<boolean>(true);
  const [password, setPassword] = useState<string>('');
  const [confirmPassword, setConfirmPassword] = useState<string>('');
  const [showPassword, setShowPassword] = useState<boolean>(false);
  const [saving, setSaving] = useState<boolean>(false);
  const [removing, setRemoving] = useState<boolean>(false);

  const fetchStatus = useCallback(async () => {
    setLoadingStatus(true);
    try {
      const token = getToken();
      if (!token) return;
      const qs = companyId ? `?company_id=${companyId}` : '';
      const res = await fetch(`${API}/commercial-policies/supervisor-password/status${qs}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setConfigured(Boolean(data.configured));
      }
    } catch {
      // ignore
    } finally {
      setLoadingStatus(false);
    }
  }, [companyId]);

  useEffect(() => {
    fetchStatus();
  }, [fetchStatus]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    const pwd = password.trim();
    if (pwd.length < 4) {
      toast.error('A Senha de Supervisor Comercial deve ter no mínimo 4 caracteres.');
      return;
    }
    if (pwd !== confirmPassword.trim()) {
      toast.error('A confirmação da senha não confere.');
      return;
    }

    setSaving(true);
    try {
      const token = getToken();
      const res = await fetch(`${API}/commercial-policies/supervisor-password`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          password: pwd,
          company_id: companyId || undefined,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.detail || 'Erro ao salvar Senha de Supervisor Comercial.');
      }
      setConfigured(true);
      setPassword('');
      setConfirmPassword('');
      toast.success(data.message || 'Senha de Supervisor Comercial salva com sucesso!');
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao salvar senha.');
    } finally {
      setSaving(false);
    }
  };

  const handleRemove = async () => {
    if (!window.confirm('Remover a Senha de Supervisor Comercial atual? Exceções comerciais ficarão bloqueadas até que uma nova senha seja cadastrada.')) {
      return;
    }
    setRemoving(true);
    try {
      const token = getToken();
      const qs = companyId ? `?company_id=${companyId}` : '';
      const res = await fetch(`${API}/commercial-policies/supervisor-password${qs}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error('Falha ao remover senha.');
      setConfigured(false);
      toast.success('Senha de Supervisor Comercial removida.');
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao remover senha.');
    } finally {
      setRemoving(false);
    }
  };

  return (
    <div
      className={`rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 ${
        compact ? 'p-4 sm:p-5' : 'p-5 sm:p-6'
      } shadow-xs space-y-4`}
    >
      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <ShieldCheck className="w-5 h-5 text-indigo-600 dark:text-indigo-400 shrink-0" />
            <h3 className="text-sm sm:text-base font-bold text-slate-900 dark:text-white">
              Senha de Supervisor Comercial (Exceções fora da Política)
            </h3>
            {loadingStatus ? (
              <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-500">
                Verificando...
              </span>
            ) : configured ? (
              <span className="text-xs font-bold px-2.5 py-0.5 rounded-full bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800">
                Configurada
              </span>
            ) : (
              <span className="text-xs font-bold px-2.5 py-0.5 rounded-full bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-200 dark:border-amber-800">
                Não definida
              </span>
            )}
          </div>
          <p className="text-[13px] text-slate-600 dark:text-slate-400 leading-relaxed max-w-3xl">
            Senha exclusiva armazenada com criptografia (hash seguro) para autorizar exceções comerciais fora da regra padrão — como{' '}
            <strong>enviar pedido da Bookinfo ao Hórus aplicando o desconto do pedido (VLR_LIQUIDO)</strong> e demais liberações de alçada comercial.
          </p>
        </div>

        {configured && (
          <button
            type="button"
            disabled={removing}
            onClick={handleRemove}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-rose-200 dark:border-rose-900/60 text-xs font-bold text-rose-700 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/30 transition-colors cursor-pointer shrink-0 self-start"
          >
            {removing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Trash2 className="w-3.5 h-3.5" />}
            Remover senha
          </button>
        )}
      </div>

      <form onSubmit={handleSave} className="grid grid-cols-1 md:grid-cols-12 gap-3 items-end pt-1">
        <div className="md:col-span-4">
          <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
            {configured ? 'Nova Senha de Supervisor Comercial' : 'Definir Senha de Supervisor Comercial *'}
          </label>
          <div className="relative">
            <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Mínimo 4 caracteres"
              className="w-full pl-9 pr-9 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
            <button
              type="button"
              tabIndex={-1}
              onClick={() => setShowPassword((prev) => !prev)}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
            >
              {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
            </button>
          </div>
        </div>

        <div className="md:col-span-4">
          <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1.5">
            Confirmar Senha *
          </label>
          <input
            type={showPassword ? 'text' : 'password'}
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            placeholder="Repita a senha"
            className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-[13px] text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </div>

        <div className="md:col-span-4">
          <button
            type="submit"
            disabled={saving || !password.trim()}
            className="w-full sm:w-auto px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[13px] font-bold flex items-center justify-center gap-2 transition-all shadow-xs disabled:opacity-50 cursor-pointer"
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            {configured ? 'Atualizar Senha Comercial' : 'Salvar Senha Comercial'}
          </button>
        </div>
      </form>
    </div>
  );
}
