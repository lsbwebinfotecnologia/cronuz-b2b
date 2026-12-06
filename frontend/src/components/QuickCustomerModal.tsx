'use client';

import { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { Building2, X, Loader2, Save, Search, UserPlus, Pencil } from 'lucide-react';
import { toast } from 'sonner';
import { getToken } from '@/lib/auth';

export type QuickCustomerRole = 'cliente' | 'fornecedor' | 'ambos';

export interface QuickCustomerRecord {
  id: number;
  name: string;
  corporate_name?: string | null;
  document?: string;
  customer_type?: string;
  email?: string | null;
  billing_emails?: string | null;
  phone?: string | null;
  is_cliente?: boolean;
  is_fornecedor?: boolean;
  [key: string]: any;
}

interface QuickCustomerModalProps {
  isOpen: boolean;
  mode: 'create' | 'edit';
  customerId?: number | null;
  initialName?: string;
  defaultRole?: QuickCustomerRole;
  onClose: () => void;
  onSaved: (customer: QuickCustomerRecord) => void;
}

const maskPhone = (val: string) => {
  const v = val.replace(/\D/g, '').substring(0, 11);
  if (v.length <= 2) return v;
  if (v.length <= 6) return `(${v.slice(0, 2)}) ${v.slice(2)}`;
  if (v.length <= 10) return `(${v.slice(0, 2)}) ${v.slice(2, 6)}-${v.slice(6)}`;
  return `(${v.slice(0, 2)}) ${v.slice(2, 7)}-${v.slice(7)}`;
};

const maskDocument = (val: string, type: string) => {
  const v = val.replace(/\D/g, '');
  if (type === 'PF') {
    const d = v.substring(0, 11);
    return d
      .replace(/^(\d{3})(\d)/, '$1.$2')
      .replace(/^(\d{3})\.(\d{3})(\d)/, '$1.$2.$3')
      .replace(/\.(\d{3})(\d)/, '.$1-$2');
  }
  const d = v.substring(0, 14);
  return d
    .replace(/^(\d{2})(\d)/, '$1.$2')
    .replace(/^(\d{2})\.(\d{3})(\d)/, '$1.$2.$3')
    .replace(/\.(\d{3})(\d)/, '.$1/$2')
    .replace(/(\d{4})(\d)/, '$1-$2');
};

const maskCEP = (val: string) =>
  val.replace(/\D/g, '').replace(/^(\d{5})(\d)/, '$1-$2').substring(0, 9);

const roleToFlags = (role: QuickCustomerRole) => ({
  is_cliente: role === 'cliente' || role === 'ambos',
  is_fornecedor: role === 'fornecedor' || role === 'ambos',
});

const flagsToRole = (isCliente?: boolean, isFornecedor?: boolean): QuickCustomerRole => {
  if (isCliente && isFornecedor) return 'ambos';
  if (isFornecedor && !isCliente) return 'fornecedor';
  return 'cliente';
};

export default function QuickCustomerModal({
  isOpen,
  mode,
  customerId,
  initialName = '',
  defaultRole = 'cliente',
  onClose,
  onSaved,
}: QuickCustomerModalProps) {
  const [loadingData, setLoadingData] = useState(false);
  const [saving, setSaving] = useState(false);
  const [lookingUpCnpj, setLookingUpCnpj] = useState(false);

  const [role, setRole] = useState<QuickCustomerRole>(defaultRole);
  const [customerType, setCustomerType] = useState<'PJ' | 'PF'>('PJ');
  const [document, setDocument] = useState('');
  const [name, setName] = useState('');
  const [corporateName, setCorporateName] = useState('');
  const [email, setEmail] = useState('');
  const [billingEmails, setBillingEmails] = useState('');
  const [phone, setPhone] = useState('');
  const [autoAddress, setAutoAddress] = useState<any | null>(null);

  useEffect(() => {
    if (!isOpen) return;

    if (mode === 'edit' && customerId) {
      let active = true;
      setLoadingData(true);
      fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/customers/${customerId}`, {
        headers: { Authorization: `Bearer ${getToken()}` },
      })
        .then(async (res) => {
          if (!res.ok) throw new Error('Não foi possível carregar os dados da empresa.');
          return res.json();
        })
        .then((data) => {
          if (!active) return;
          const cType = data.customer_type === 'PF' ? 'PF' : 'PJ';
          setCustomerType(cType);
          setDocument(maskDocument(data.document || '', cType));
          setName(data.name || '');
          setCorporateName(data.corporate_name || '');
          setEmail(data.email || '');
          setBillingEmails(data.billing_emails || '');
          setPhone(data.phone ? maskPhone(data.phone) : '');
          setRole(flagsToRole(data.is_cliente ?? true, data.is_fornecedor ?? false));
          setAutoAddress(null);
        })
        .catch((err: any) => {
          if (active) {
            toast.error(err?.message || 'Erro ao carregar empresa.');
            onClose();
          }
        })
        .finally(() => {
          if (active) setLoadingData(false);
        });
      return () => {
        active = false;
      };
    } else {
      // Modo criação rápida
      const rawDigits = initialName.replace(/\D/g, '');
      const looksLikeDoc = rawDigits.length >= 11 && rawDigits.length === initialName.replace(/[\s.\-\/]/g, '').length;
      const inferredType: 'PJ' | 'PF' = looksLikeDoc && rawDigits.length === 11 ? 'PF' : 'PJ';

      setRole(defaultRole);
      setCustomerType(inferredType);
      setDocument(looksLikeDoc ? maskDocument(rawDigits, inferredType) : '');
      setName(looksLikeDoc ? '' : initialName.trim());
      setCorporateName('');
      setEmail('');
      setBillingEmails('');
      setPhone('');
      setAutoAddress(null);
      setLoadingData(false);
    }
  }, [isOpen, mode, customerId, initialName, defaultRole]);

  const fetchCnpjData = async (cleanCnpj: string) => {
    if (cleanCnpj.length !== 14) return;
    setLookingUpCnpj(true);
    try {
      const res = await fetch(`https://brasilapi.com.br/api/cnpj/v1/${cleanCnpj}`);
      if (!res.ok) {
        toast.error('CNPJ não localizado na Receita Federal. Preencha manualmente.');
        return;
      }
      const data = await res.json();
      setName((prev) => data.nome_fantasia || data.razao_social || prev);
      setCorporateName((prev) => data.razao_social || prev);
      if (data.ddd_telefone_1) {
        setPhone((prev) => prev || maskPhone(String(data.ddd_telefone_1)));
      }
      if (data.email) {
        setEmail((prev) => prev || String(data.email).toLowerCase());
      }
      if (data.cep) {
        setAutoAddress({
          street: data.logradouro || 'Não informado',
          number: data.numero || 'S/N',
          complement: data.complemento || '',
          neighborhood: data.bairro || 'Centro',
          city: data.municipio || 'Não informada',
          state: data.uf || 'SP',
          zip_code: maskCEP(String(data.cep)),
          ibge_code: data.codigo_municipio_ibge ? String(data.codigo_municipio_ibge) : '',
          type: 'MAIN',
        });
      }
      toast.success('Dados preenchidos via Receita Federal!');
    } catch {
      toast.error('Falha ao consultar CNPJ na Receita Federal.');
    } finally {
      setLookingUpCnpj(false);
    }
  };

  const handleDocumentChange = (rawVal: string) => {
    const masked = maskDocument(rawVal, customerType);
    setDocument(masked);
    if (customerType === 'PJ' && mode === 'create') {
      const clean = masked.replace(/\D/g, '');
      if (clean.length === 14) {
        fetchCnpjData(clean);
      }
    }
  };

  const handleTypeSwitch = (nextType: 'PJ' | 'PF') => {
    setCustomerType(nextType);
    setDocument((prev) => maskDocument(prev, nextType));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    e.stopPropagation();

    const cleanDoc = document.replace(/\D/g, '');
    const cleanName = name.trim();

    if (!cleanName) {
      toast.error('Informe o Nome / Nome Fantasia.');
      return;
    }
    if (customerType === 'PJ' && cleanDoc.length !== 14) {
      toast.error('Informe um CNPJ válido com 14 dígitos.');
      return;
    }
    if (customerType === 'PF' && cleanDoc.length !== 11) {
      toast.error('Informe um CPF válido com 11 dígitos.');
      return;
    }

    setSaving(true);
    try {
      const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
      const flags = roleToFlags(role);
      const payload: Record<string, any> = {
        customer_type: customerType,
        document: cleanDoc,
        name: cleanName,
        corporate_name: corporateName.trim() || null,
        email: email.trim() || null,
        billing_emails: billingEmails.trim() || null,
        phone: phone.trim() || null,
        ...flags,
      };

      if (mode === 'create' && autoAddress) {
        payload.addresses = [autoAddress];
      }

      const url = mode === 'edit' && customerId ? `${apiBase}/customers/${customerId}` : `${apiBase}/customers`;
      const method = mode === 'edit' && customerId ? 'PATCH' : 'POST';

      const res = await fetch(url, {
        method,
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${getToken()}`,
        },
        body: JSON.stringify(payload),
      });

      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg =
          typeof data?.detail === 'string'
            ? data.detail
            : mode === 'edit'
              ? 'Erro ao atualizar empresa.'
              : 'Erro ao cadastrar empresa.';
        throw new Error(msg);
      }

      toast.success(mode === 'edit' ? 'Dados atualizados com sucesso!' : 'Empresa cadastrada com sucesso!');
      onSaved(data);
      onClose();
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao salvar cadastro.');
    } finally {
      setSaving(false);
    }
  };

  if (!isOpen || typeof window === 'undefined') return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center p-3 sm:p-4 bg-slate-950/65 backdrop-blur-xs"
      onClick={(e) => {
        e.stopPropagation();
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="w-full max-w-xl max-h-[92vh] bg-white dark:bg-slate-900 rounded-2xl shadow-2xl border border-slate-200 dark:border-slate-800 flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-150"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header fixo */}
        <div className="shrink-0 px-5 py-4 border-b border-slate-100 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/80 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="p-2 rounded-xl bg-[var(--color-primary-base)]/10 text-[var(--color-primary-base)] shrink-0">
              {mode === 'edit' ? <Pencil className="w-4 h-4" /> : <UserPlus className="w-4 h-4" />}
            </div>
            <div className="min-w-0">
              <h3 className="text-sm sm:text-base font-bold text-slate-900 dark:text-white truncate">
                {mode === 'edit' ? 'Editar Cliente / Fornecedor' : 'Cadastro Rápido de Cliente / Fornecedor'}
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400 truncate">
                {mode === 'edit'
                  ? 'Altere os dados básicos sem sair do lançamento atual.'
                  : 'Preencha os campos essenciais — o vínculo será aplicado automaticamente.'}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-200/70 dark:hover:text-slate-200 dark:hover:bg-slate-800 transition shrink-0"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Body rolável */}
        {loadingData ? (
          <div className="flex-1 flex items-center justify-center py-16 text-slate-500 gap-2">
            <Loader2 className="w-5 h-5 animate-spin text-[var(--color-primary-base)]" />
            <span className="text-sm">Carregando dados da empresa...</span>
          </div>
        ) : (
          <form id="quick-customer-form" onSubmit={handleSubmit} className="flex-1 overflow-y-auto p-5 space-y-4">
            {/* Perfil + Tipo de Pessoa */}
            <div className="grid grid-cols-1 sm:grid-cols-12 gap-3">
              <div className="sm:col-span-8">
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1.5">
                  Perfil do Cadastro
                </label>
                <div className="grid grid-cols-3 gap-1.5 p-1 rounded-xl bg-slate-100 dark:bg-slate-950 border border-slate-200 dark:border-slate-800">
                  {(
                    [
                      { id: 'cliente', label: 'Cliente' },
                      { id: 'fornecedor', label: 'Fornecedor' },
                      { id: 'ambos', label: 'Ambos' },
                    ] as const
                  ).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setRole(opt.id)}
                      className={`py-2 px-2 rounded-lg text-[13px] font-semibold transition-all ${
                        role === opt.id
                          ? 'bg-white dark:bg-slate-800 text-[var(--color-primary-base)] shadow-xs'
                          : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="sm:col-span-4">
                <label className="block text-xs font-semibold text-slate-600 dark:text-slate-400 mb-1.5">
                  Tipo
                </label>
                <div className="grid grid-cols-2 gap-1.5 p-1 rounded-xl bg-slate-100 dark:bg-slate-950 border border-slate-200 dark:border-slate-800">
                  {(['PJ', 'PF'] as const).map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => handleTypeSwitch(t)}
                      className={`py-2 px-2 rounded-lg text-[13px] font-semibold transition-all ${
                        customerType === t
                          ? 'bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-xs'
                          : 'text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
                      }`}
                    >
                      {t}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {/* Documento (CNPJ / CPF) com busca Receita */}
            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                {customerType === 'PJ' ? 'CNPJ' : 'CPF'} <span className="text-rose-500">*</span>
              </label>
              <div className="flex gap-2">
                <input
                  type="text"
                  required
                  value={document}
                  onChange={(e) => handleDocumentChange(e.target.value)}
                  placeholder={customerType === 'PJ' ? '00.000.000/0000-00' : '000.000.000-00'}
                  className="flex-1 px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white text-[13px] font-mono outline-none focus:ring-2 focus:ring-[var(--color-primary-base)]/20 focus:border-[var(--color-primary-base)]"
                />
                {customerType === 'PJ' && (
                  <button
                    type="button"
                    disabled={lookingUpCnpj || document.replace(/\D/g, '').length !== 14}
                    onClick={() => fetchCnpjData(document.replace(/\D/g, ''))}
                    title="Consultar dados na Receita Federal pelo CNPJ"
                    className="px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:border-[var(--color-primary-base)] hover:text-[var(--color-primary-base)] text-[13px] font-semibold transition disabled:opacity-50 flex items-center gap-1.5 shrink-0"
                  >
                    {lookingUpCnpj ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}
                    <span className="hidden sm:inline">Receita</span>
                  </button>
                )}
              </div>
            </div>

            {/* Nome / Fantasia + Razão Social */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div className={customerType === 'PF' ? 'sm:col-span-2' : ''}>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                  {customerType === 'PJ' ? 'Nome Fantasia / Identificação' : 'Nome Completo'}{' '}
                  <span className="text-rose-500">*</span>
                </label>
                <input
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder={customerType === 'PJ' ? 'Ex: Banco Itaú / Editora Exemplo' : 'Nome completo'}
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white text-[13px] outline-none focus:ring-2 focus:ring-[var(--color-primary-base)]/20 focus:border-[var(--color-primary-base)]"
                />
              </div>

              {customerType === 'PJ' && (
                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                    Razão Social
                  </label>
                  <input
                    type="text"
                    value={corporateName}
                    onChange={(e) => setCorporateName(e.target.value)}
                    placeholder="Razão Social Ltda"
                    className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white text-[13px] outline-none focus:ring-2 focus:ring-[var(--color-primary-base)]/20 focus:border-[var(--color-primary-base)]"
                  />
                </div>
              )}
            </div>

            {/* E-mail + Telefone */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                  E-mail Principal
                </label>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="contato@empresa.com.br"
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white text-[13px] outline-none focus:ring-2 focus:ring-[var(--color-primary-base)]/20 focus:border-[var(--color-primary-base)]"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                  Telefone / WhatsApp
                </label>
                <input
                  type="text"
                  value={phone}
                  onChange={(e) => setPhone(maskPhone(e.target.value))}
                  placeholder="(11) 99999-9999"
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white text-[13px] outline-none focus:ring-2 focus:ring-[var(--color-primary-base)]/20 focus:border-[var(--color-primary-base)]"
                />
              </div>
            </div>

            {/* E-mails de Faturamento */}
            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                E-mails Financeiro / Faturamento <span className="font-normal text-slate-400">(opcional, separados por vírgula)</span>
              </label>
              <input
                type="text"
                value={billingEmails}
                onChange={(e) => setBillingEmails(e.target.value)}
                placeholder="financeiro@empresa.com.br, fiscal@empresa.com.br"
                className="w-full px-3.5 py-2.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-white text-[13px] outline-none focus:ring-2 focus:ring-[var(--color-primary-base)]/20 focus:border-[var(--color-primary-base)]"
              />
            </div>

            {mode === 'create' && autoAddress && (
              <div className="flex items-center gap-2 px-3 py-2 rounded-xl bg-emerald-50 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800/60 text-xs text-emerald-700 dark:text-emerald-300">
                <Building2 className="w-4 h-4 shrink-0" />
                <span>
                  Endereço principal preenchido via Receita: {autoAddress.street}, {autoAddress.number} — {autoAddress.city}/{autoAddress.state}
                </span>
              </div>
            )}
          </form>
        )}

        {/* Footer fixo */}
        <div className="shrink-0 px-5 py-3.5 border-t border-slate-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/70 flex items-center justify-end gap-2.5">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-xl text-sm font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-200/70 dark:hover:bg-slate-800 transition"
          >
            Cancelar
          </button>
          <button
            type="submit"
            form="quick-customer-form"
            disabled={saving || loadingData}
            className="px-5 py-2 rounded-xl text-sm font-bold bg-[var(--color-primary-base)] hover:bg-[var(--color-primary-hover)] text-white transition disabled:opacity-50 flex items-center gap-2 shadow-xs"
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            {saving ? 'Salvando...' : mode === 'edit' ? 'Salvar Alterações' : 'Cadastrar e Selecionar'}
          </button>
        </div>
      </div>
    </div>,
    window.document.body
  );
}
