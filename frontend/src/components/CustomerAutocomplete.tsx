'use client';

import { useState, useEffect, useRef } from 'react';
import { Search, ChevronDown, Check, X, Loader2, RefreshCw, Plus, Pencil } from 'lucide-react';
import { getToken } from '@/lib/auth';
import { toast } from 'sonner';
import QuickCustomerModal, { QuickCustomerRole, QuickCustomerRecord } from '@/components/QuickCustomerModal';

interface Customer {
  id: number;
  name: string;
  document?: string;
  corporate_name?: string;
  id_guid?: string;
  [key: string]: any;
}

interface CustomerAutocompleteProps {
  value: string | number;
  onChange: (id: string, customer: Customer | null) => void;
  required?: boolean;
  className?: string;
  placeholder?: string;
  compact?: boolean;
  enableHorusGuidSync?: boolean;
  enableQuickCreate?: boolean;
  enableQuickEdit?: boolean;
  defaultQuickRole?: QuickCustomerRole;
  onCustomerUpdated?: (customer: Customer) => void;
}

export default function CustomerAutocomplete({
  value,
  onChange,
  required = false,
  className = "",
  placeholder = "Buscar cliente...",
  compact = false,
  enableHorusGuidSync = false,
  enableQuickCreate = false,
  enableQuickEdit = false,
  defaultQuickRole = 'cliente',
  onCustomerUpdated,
}: CustomerAutocompleteProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [searchTerm, setSearchTerm] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [options, setOptions] = useState<Customer[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [selectedCustomer, setSelectedCustomer] = useState<Customer | null>(null);
  const [syncingCustomerId, setSyncingCustomerId] = useState<number | null>(null);
  const [quickModalOpen, setQuickModalOpen] = useState(false);
  const [quickModalMode, setQuickModalMode] = useState<'create' | 'edit'>('create');
  const [quickInitialName, setQuickInitialName] = useState('');
  
  const wrapperRef = useRef<HTMLDivElement>(null);

  // Close dropdown on outside click
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (wrapperRef.current && !wrapperRef.current.contains(event.target as Node)) {
        setIsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  // Fetch initial selected customer if we have a value but no selectedCustomer object
  useEffect(() => {
    if (value && !selectedCustomer) {
      const fetchInitial = async () => {
        try {
          const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/customers/${value}`, {
            headers: { 'Authorization': `Bearer ${getToken()}` }
          });
          if (res.ok) {
            const data = await res.json();
            setSelectedCustomer(data);
          }
        } catch (e) {
          console.error("Failed to fetch initial customer", e);
        }
      };
      fetchInitial();
    } else if (!value) {
      setSelectedCustomer(null);
    }
  }, [value, selectedCustomer]);

  // Debounce search term
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchTerm);
    }, 500);
    return () => clearTimeout(timer);
  }, [searchTerm]);

  // Fetch options based on debounced search
  useEffect(() => {
    if (!isOpen) return;

    const fetchCustomers = async () => {
      setIsLoading(true);
      try {
        const queryParams = new URLSearchParams({ limit: '15' });
        if (debouncedSearch) {
          queryParams.append('search', debouncedSearch);
        }
        
        const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/customers?${queryParams.toString()}`, {
          headers: { 'Authorization': `Bearer ${getToken()}` }
        });
        
        if (res.ok) {
          const data = await res.json();
          // API returns an array of customers
          setOptions(Array.isArray(data) ? data : data.items || []);
        } else {
          toast.error("Erro ao carregar clientes.");
        }
      } catch (e) {
        console.error(e);
      } finally {
        setIsLoading(false);
      }
    };

    fetchCustomers();
  }, [debouncedSearch, isOpen]);

  const handleSelect = (customer: Customer) => {
    setSelectedCustomer(customer);
    onChange(customer.id.toString(), customer);
    setSearchTerm('');
    setIsOpen(false);
  };

  const handleSyncHorusGuid = async (e: React.MouseEvent, customer: Customer) => {
    e.stopPropagation();
    if (syncingCustomerId !== null) return;
    setSyncingCustomerId(customer.id);
    try {
      const res = await fetch(
        `${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'}/orders/intake/customers/${customer.id}/sync-horus-guid`,
        {
          method: 'POST',
          headers: {
            Authorization: `Bearer ${getToken()}`,
          },
        }
      );
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const msg =
          typeof data?.detail === 'string'
            ? data.detail
            : data?.detail?.message || 'Não foi possível obter o ID_GUID no Hórus.';
        toast.error(msg);
        return;
      }

      const updatedFields = data?.customer || {};
      const updatedCustomer: Customer = {
        ...customer,
        ...updatedFields,
      };

      setOptions((prev) =>
        prev.map((opt) => (opt.id === customer.id ? updatedCustomer : opt))
      );

      if (selectedCustomer?.id === customer.id || String(value) === String(customer.id)) {
        setSelectedCustomer(updatedCustomer);
        onChange(updatedCustomer.id.toString(), updatedCustomer);
      }

      onCustomerUpdated?.(updatedCustomer);
      toast.success(data?.message || 'ID_GUID sincronizado com o Hórus!');
    } catch (err: any) {
      toast.error(err?.message || 'Erro de conexão ao consultar o Hórus.');
    } finally {
      setSyncingCustomerId(null);
    }
  };

  const handleClear = (e: React.MouseEvent) => {
    e.stopPropagation();
    setSelectedCustomer(null);
    onChange('', null);
    setSearchTerm('');
    if (!isOpen) {
      setIsOpen(true);
    }
  };

  const handleOpenQuickCreate = (e: React.MouseEvent, prefill = '') => {
    e.stopPropagation();
    setQuickModalMode('create');
    setQuickInitialName(prefill);
    setIsOpen(false);
    setQuickModalOpen(true);
  };

  const handleOpenQuickEdit = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (!selectedCustomer?.id) return;
    setQuickModalMode('edit');
    setQuickInitialName('');
    setIsOpen(false);
    setQuickModalOpen(true);
  };

  const handleQuickSaved = (saved: QuickCustomerRecord) => {
    const normalized: Customer = {
      ...saved,
      id: saved.id,
      name: saved.name,
      document: saved.document || undefined,
      corporate_name: saved.corporate_name || undefined,
    };
    setSelectedCustomer(normalized);
    setOptions((prev) => {
      const exists = prev.some((opt) => opt.id === normalized.id);
      return exists
        ? prev.map((opt) => (opt.id === normalized.id ? normalized : opt))
        : [normalized, ...prev];
    });
    setSearchTerm('');
    onChange(normalized.id.toString(), normalized);
    onCustomerUpdated?.(normalized);
  };

  return (
    <div className={`relative ${className}`} ref={wrapperRef}>
      {/* Hidden input for HTML5 required validation */}
      <input type="text" required={required} value={value} onChange={() => {}} className="absolute opacity-0 w-0 h-0" tabIndex={-1} />

      <div className="flex items-center gap-1.5">
        <div 
          className={`flex-1 min-w-0 ${compact ? 'h-9 px-3 py-1.5 text-[13px]' : 'px-3.5 py-2.5 text-sm'} flex items-center justify-between cursor-pointer border rounded-xl transition-colors shadow-xs overflow-hidden
            ${isOpen 
              ? 'border-[var(--color-primary-base)] ring-2 ring-[var(--color-primary-base)]/20 bg-white dark:bg-slate-950' 
              : 'border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950 hover:border-slate-300 dark:hover:border-slate-700'
            }`}
          onClick={() => setIsOpen(!isOpen)}
        >
          <div className="flex-1 min-w-0 truncate">
            {selectedCustomer ? (
              <span className="text-slate-900 dark:text-white font-medium truncate block">
                {selectedCustomer.horus_cod_cli || selectedCustomer.horus_cod_fornecedor || selectedCustomer.id} - {selectedCustomer.name}
                {selectedCustomer.corporate_name && selectedCustomer.corporate_name !== selectedCustomer.name && ` (${selectedCustomer.corporate_name})`}
              </span>
            ) : (
              <span className="text-slate-500 dark:text-slate-400 truncate block">{placeholder}</span>
            )}
          </div>
          
          <div className="flex items-center gap-1 ml-2 shrink-0">
            {enableQuickEdit && selectedCustomer && (
              <button
                type="button"
                onClick={handleOpenQuickEdit}
                title="Editar dados básicos da empresa"
                className="p-1 hover:bg-indigo-100 dark:hover:bg-indigo-900/40 rounded-lg transition-colors text-indigo-600 dark:text-indigo-400"
              >
                <Pencil className="w-3.5 h-3.5" />
              </button>
            )}
            {selectedCustomer && (
              <button 
                type="button" 
                onClick={handleClear}
                title="Limpar seleção"
                className="p-1 hover:bg-slate-200 dark:hover:bg-slate-800 rounded-full transition-colors text-slate-400 hover:text-slate-600 dark:hover:text-slate-300"
              >
                <X className="w-4 h-4" />
              </button>
            )}
            <ChevronDown className={`w-4 h-4 text-slate-400 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
          </div>
        </div>

        {enableQuickCreate && (
          <button
            type="button"
            onClick={(e) => handleOpenQuickCreate(e, searchTerm)}
            title="Cadastro rápido de Cliente / Fornecedor"
            className={`${compact ? 'h-9 px-2.5' : 'h-[42px] px-3'} shrink-0 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:border-[var(--color-primary-base)] hover:text-[var(--color-primary-base)] hover:bg-[var(--color-primary-base)]/5 text-slate-600 dark:text-slate-300 transition-colors flex items-center justify-center shadow-xs`}
          >
            <Plus className="w-4 h-4" />
          </button>
        )}
      </div>

      {isOpen && (
        <div
          className={`absolute left-0 z-50 mt-2 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl shadow-xl overflow-hidden flex flex-col max-h-[380px] ${
            enableHorusGuidSync ? 'min-w-full sm:min-w-[480px] max-w-[92vw]' : 'min-w-full sm:min-w-[440px] max-w-[92vw]'
          }`}
        >
          <div className="p-3 border-b border-slate-100 dark:border-slate-800 relative bg-slate-50/50 dark:bg-slate-900/50">
            <Search className="absolute left-6 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
            <input 
              autoFocus
              type="text"
              placeholder="Digite nome, CPF/CNPJ ou ID..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full pl-10 pr-4 py-2 bg-white dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-lg text-sm focus:outline-none focus:border-[var(--color-primary-base)] transition-colors"
            />
          </div>
          
          <div className="overflow-y-auto flex-1 p-2">
            {isLoading ? (
              <div className="flex items-center justify-center p-4 text-slate-500 dark:text-slate-400">
                <Loader2 className="w-5 h-5 animate-spin" />
                <span className="ml-2 text-sm">Buscando...</span>
              </div>
            ) : options.length > 0 ? (
              <ul className="space-y-1">
                {options.map((customer) => {
                  const displayCode = customer.horus_cod_cli || customer.horus_cod_fornecedor || customer.id;
                  const hasGuid = Boolean(customer.id_guid);
                  const isSyncingThis = syncingCustomerId === customer.id;
                  return (
                    <li 
                      key={customer.id}
                      onClick={() => handleSelect(customer)}
                      className={`flex items-center justify-between gap-2 p-2.5 rounded-lg cursor-pointer transition-colors text-[13px]
                        ${value == customer.id.toString() 
                          ? 'bg-[var(--color-primary-base)]/10 text-[var(--color-primary-base)] font-medium' 
                          : 'text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                        }`}
                    >
                      <div className="flex flex-col min-w-0 flex-1">
                        <span className="truncate font-semibold">
                          {displayCode} - {customer.name}
                          {customer.corporate_name && customer.corporate_name !== customer.name && (
                            <span className="font-normal text-slate-500 dark:text-slate-400"> ({customer.corporate_name})</span>
                          )}
                        </span>
                        {(customer.document || customer.city) && (
                          <span className="text-xs opacity-75 mt-0.5 font-mono truncate">
                            {customer.document || ''}
                            {customer.document && customer.city ? ' • ' : ''}
                            {customer.city ? `${customer.city}${customer.state ? ` / ${customer.state}` : ''}` : ''}
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-1.5 shrink-0">
                        {enableHorusGuidSync && (
                          hasGuid ? (
                            <span
                              title={`Habilitado no Hórus B2B (ID_GUID: ${customer.id_guid})`}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800 whitespace-nowrap"
                            >
                              ✓ ID_GUID
                            </span>
                          ) : (
                            <button
                              type="button"
                              disabled={syncingCustomerId !== null}
                              onClick={(e) => handleSyncHorusGuid(e, customer)}
                              title="Cliente sem ID_GUID — clique para buscar e habilitar agora na API B2B do Hórus"
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-bold bg-indigo-50 text-indigo-700 hover:bg-indigo-600 hover:text-white border border-indigo-200 hover:border-indigo-600 dark:bg-indigo-950/50 dark:text-indigo-300 dark:border-indigo-800 dark:hover:bg-indigo-600 dark:hover:text-white transition-colors disabled:opacity-50 cursor-pointer whitespace-nowrap"
                            >
                              {isSyncingThis ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              ) : (
                                <RefreshCw className="w-3.5 h-3.5" />
                              )}
                              <span>{isSyncingThis ? 'Buscando...' : 'Buscar ID_GUID'}</span>
                            </button>
                          )
                        )}
                        {value == customer.id.toString() && <Check className="w-4 h-4 shrink-0" />}
                      </div>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <div className="p-4 text-center space-y-2.5">
                <p className="text-sm text-slate-500 dark:text-slate-400">
                  Nenhum cliente/fornecedor encontrado.
                </p>
                {enableQuickCreate && (
                  <button
                    type="button"
                    onClick={(e) => handleOpenQuickCreate(e, searchTerm)}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[var(--color-primary-base)]/10 hover:bg-[var(--color-primary-base)] text-[var(--color-primary-base)] hover:text-white text-[13px] font-semibold transition-colors"
                  >
                    <Plus className="w-4 h-4" />
                    {searchTerm.trim() ? `Cadastrar "${searchTerm.trim()}"` : 'Cadastrar novo Cliente / Fornecedor'}
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {(enableQuickCreate || enableQuickEdit) && (
        <QuickCustomerModal
          isOpen={quickModalOpen}
          mode={quickModalMode}
          customerId={quickModalMode === 'edit' ? selectedCustomer?.id : null}
          initialName={quickInitialName}
          defaultRole={defaultQuickRole}
          onClose={() => setQuickModalOpen(false)}
          onSaved={handleQuickSaved}
        />
      )}
    </div>
  );
}
