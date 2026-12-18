'use client';

import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import {
  Boxes,
  ArrowLeft,
  Upload,
  FileSpreadsheet,
  Loader2,
  Info,
  X,
  Database,
  Building2,
  CheckCircle2,
} from 'lucide-react';
import { getToken, getUser } from '@/lib/auth';
import { toast } from 'sonner';

interface SellerBranchItem {
  id: number;
  nome: string;
  cod_empresa: string;
  cod_filial: string;
  cod_local?: string | null;
  cod_local_estoque: string[];
  active: boolean;
}

export default function NewInventoryPage() {
  const router = useRouter();
  const user = getUser();
  const companyId = user?.company_id;
  const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

  const [name, setName] = useState('');
  const [code, setCode] = useState('');
  const [description, setDescription] = useState('');

  // Fonte da Carga: Planilha vs Horus Direct
  const [catalogSource, setCatalogSource] = useState<'sheet' | 'horus_direct'>('sheet');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);

  // Horus Direct & Filiais
  const [horusDirectEnabled, setHorusDirectEnabled] = useState(false);
  const [horusDatabase, setHorusDatabase] = useState<string | null>(null);
  const [branches, setBranches] = useState<SellerBranchItem[]>([]);
  const [selectedBranchId, setSelectedBranchId] = useState<string>('');
  const [selectedLocalEstoque, setSelectedLocalEstoque] = useState<string>('');
  const [onlyWithStock, setOnlyWithStock] = useState<boolean>(true);

  const [loading, setLoading] = useState(false);
  const [loadingStage, setLoadingStage] = useState<string>('');

  useEffect(() => {
    if (!companyId) return;
    async function loadHorusStatus() {
      try {
        const token = getToken();
        const res = await fetch(`${apiUrl}/companies/${companyId}/inventory/horus-direct/status`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (res.ok) {
          const data = await res.json();
          setHorusDirectEnabled(Boolean(data.horus_sql_enabled));
          setHorusDatabase(data.horus_sql_database || null);
          const list: SellerBranchItem[] = data.branches || [];
          setBranches(list);
          if (list.length > 0) {
            setSelectedBranchId(String(list[0].id));
            const firstLoc = list[0].cod_local_estoque?.[0] || list[0].cod_local || '';
            setSelectedLocalEstoque(firstLoc);
          }
        }
      } catch {
        // Silencioso: apenas mantém modo planilha disponível
      }
    }
    loadHorusStatus();
  }, [companyId, apiUrl]);

  const currentBranch = branches.find((b) => String(b.id) === selectedBranchId);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!companyId) return;

    if (!name.trim()) {
      toast.error('Informe o nome do inventário.');
      return;
    }

    if (catalogSource === 'horus_direct') {
      if (!selectedBranchId) {
        toast.error('Selecione a Filial para carregar os produtos do Horus Direct.');
        return;
      }
      if (!selectedLocalEstoque.trim()) {
        toast.error('Informe ou selecione o Local de Estoque da filial.');
        return;
      }
    }

    setLoading(true);
    setLoadingStage('Criando inventário...');
    const token = getToken();

    try {
      // 1. Criar cabeçalho do inventário (já vinculando Filial/Local se selecionado)
      const createRes = await fetch(`${apiUrl}/companies/${companyId}/inventory`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          name: name.trim(),
          code: code.trim() || undefined,
          description: description.trim() || undefined,
          branch_id: selectedBranchId ? Number(selectedBranchId) : undefined,
          cod_local_estoque: selectedLocalEstoque.trim() || undefined,
        }),
      });

      if (!createRes.ok) {
        const err = await createRes.json();
        throw new Error(err.detail || 'Erro ao criar inventário.');
      }

      const invData = await createRes.json();
      const invId = invData.id;

      // 2. Carga via Horus Direct OU Planilha
      if (catalogSource === 'horus_direct' && horusDirectEnabled) {
        setLoadingStage('Importando catálogo e gavetas do Horus Direct (pode levar alguns segundos)...');
        toast.info('Consultando catálogo e gavetas diretamente no Horus Direct...');

        const importRes = await fetch(`${apiUrl}/companies/${companyId}/inventory/${invId}/import-horus-direct`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            branch_id: Number(selectedBranchId),
            cod_local_estoque: selectedLocalEstoque.trim(),
            only_with_stock: onlyWithStock,
          }),
        });

        if (!importRes.ok) {
          const err = await importRes.json();
          toast.warning(`Inventário criado, mas houve erro ao carregar do Horus Direct: ${err.detail || 'Erro na consulta'}`);
        } else {
          const importData = await importRes.json();
          toast.success(importData.message || 'Catálogo Horus Direct importado com sucesso!');
        }
      } else if (selectedFile) {
        setLoadingStage('Processando planilha de produtos...');
        toast.info('Enviando e processando base de produtos...');
        const formData = new FormData();
        formData.append('file', selectedFile);

        const uploadRes = await fetch(`${apiUrl}/companies/${companyId}/inventory/${invId}/upload-sheet`, {
          method: 'POST',
          headers: {
            Authorization: `Bearer ${token}`,
          },
          body: formData,
        });

        if (!uploadRes.ok) {
          const err = await uploadRes.json();
          toast.warning(`Inventário criado, mas houve aviso na planilha: ${err.detail || 'Erro no processamento'}`);
        } else {
          const uploadData = await uploadRes.json();
          toast.success(uploadData.message || 'Base carregada com sucesso!');
        }
      } else {
        toast.success('Inventário criado com sucesso!');
      }

      router.push(`/inventory/${invId}`);
    } catch (err: any) {
      toast.error(err.message || 'Falha ao processar criação.');
    } finally {
      setLoading(false);
      setLoadingStage('');
    }
  }

  return (
    <div className="p-4 sm:p-8 max-w-4xl mx-auto space-y-6">
      {/* Voltar */}
      <Link
        href="/inventory"
        className="inline-flex items-center gap-2 text-sm text-slate-500 hover:text-slate-900 dark:hover:text-white transition-colors"
      >
        <ArrowLeft className="h-4 w-4" />
        Voltar para lista de inventários
      </Link>

      {/* Header */}
      <div className="flex items-center gap-3 border-b border-slate-200 dark:border-slate-800 pb-5">
        <div className="p-3 rounded-2xl bg-teal-500/10 text-teal-600 dark:text-teal-400 border border-teal-500/20">
          <Boxes className="h-7 w-7" />
        </div>
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-slate-900 dark:text-white">
            Novo Inventário de Estoque
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Cadastre os dados da contagem e importe a base de produtos por Planilha ou direto do Horus Direct.
          </p>
        </div>
      </div>

      <form onSubmit={handleCreate} className="space-y-6">
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 sm:p-6 shadow-sm space-y-5">
          <h2 className="text-base font-bold text-slate-900 dark:text-white">
            1. Identificação do Inventário
          </h2>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div className="sm:col-span-2 space-y-1.5">
              <label className="text-xs font-semibold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                Nome do Inventário <span className="text-rose-500">*</span>
              </label>
              <input
                type="text"
                required
                placeholder="Ex: Balanço Geral - Loja Matriz"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-semibold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                Código de Referência
              </label>
              <input
                type="text"
                placeholder="Automático (INV-...)"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
              />
            </div>
          </div>

          {branches.length > 0 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-1">
              <div className="space-y-1.5">
                <label className="text-xs font-semibold uppercase tracking-wider text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
                  <Building2 className="h-3.5 w-3.5 text-teal-600" />
                  Filial Vinculada (Opcional)
                </label>
                <select
                  value={selectedBranchId}
                  onChange={(e) => {
                    setSelectedBranchId(e.target.value);
                    const br = branches.find((b) => String(b.id) === e.target.value);
                    const firstLoc = br?.cod_local_estoque?.[0] || br?.cod_local || '';
                    setSelectedLocalEstoque(firstLoc);
                  }}
                  className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                >
                  <option value="">Sem filial específica</option>
                  {branches.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.nome} (Emp {b.cod_empresa} / Fil {b.cod_filial})
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-semibold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                  Local de Estoque (Gavetas Horus)
                </label>
                {currentBranch && currentBranch.cod_local_estoque.length > 0 ? (
                  <select
                    value={selectedLocalEstoque}
                    onChange={(e) => setSelectedLocalEstoque(e.target.value)}
                    className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                  >
                    <option value="">Selecione o Local...</option>
                    {currentBranch.cod_local_estoque.map((loc) => (
                      <option key={loc} value={loc}>
                        Local {loc}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type="text"
                    placeholder="Ex: 1"
                    value={selectedLocalEstoque}
                    onChange={(e) => setSelectedLocalEstoque(e.target.value)}
                    className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                  />
                )}
              </div>
            </div>
          )}

          <div className="space-y-1.5">
            <label className="text-xs font-semibold uppercase tracking-wider text-slate-700 dark:text-slate-300">
              Observações / Instruções Gerais
            </label>
            <textarea
              rows={2}
              placeholder="Instruções para a equipe de contagem, observações sobre prateleiras ou filiais..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full px-3.5 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
            />
          </div>
        </div>

        {/* Seção 2: Carga da Base Esperada */}
        <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 sm:p-6 shadow-sm space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              2. Carga da Base Esperada
            </h2>
            <span className="text-xs text-slate-400 font-medium">Opcional no momento da abertura</span>
          </div>

          {/* Seletor de Origem (somente aparece a opção Horus Direct se estiver ativo para o seller) */}
          {horusDirectEnabled && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <button
                type="button"
                onClick={() => setCatalogSource('horus_direct')}
                className={`flex items-start gap-3 p-4 rounded-xl border text-left transition-all ${
                  catalogSource === 'horus_direct'
                    ? 'border-indigo-500 bg-indigo-50/60 dark:bg-indigo-950/30 ring-1 ring-indigo-500/30'
                    : 'border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700'
                }`}
              >
                <div className="p-2 rounded-lg bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 shrink-0">
                  <Database className="h-5 w-5" />
                </div>
                <div>
                  <div className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                    Horus Direct (Automático)
                    {catalogSource === 'horus_direct' && <CheckCircle2 className="h-4 w-4 text-indigo-600" />}
                  </div>
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                    Puxa ISBN, Título, Editora, Categoria e Gaveta (<code>ITENS_LOCAL</code>) direto do SQL Horus ({horusDatabase}).
                  </p>
                </div>
              </button>

              <button
                type="button"
                onClick={() => setCatalogSource('sheet')}
                className={`flex items-start gap-3 p-4 rounded-xl border text-left transition-all ${
                  catalogSource === 'sheet'
                    ? 'border-teal-500 bg-teal-50/60 dark:bg-teal-950/30 ring-1 ring-teal-500/30'
                    : 'border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700'
                }`}
              >
                <div className="p-2 rounded-lg bg-teal-500/10 text-teal-600 dark:text-teal-400 shrink-0">
                  <FileSpreadsheet className="h-5 w-5" />
                </div>
                <div>
                  <div className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                    Importar Planilha (.xlsx / .csv)
                    {catalogSource === 'sheet' && <CheckCircle2 className="h-4 w-4 text-teal-600" />}
                  </div>
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                    Envie uma planilha manual com ISBN, Título, Editora, Categoria e Endereço.
                  </p>
                </div>
              </button>
            </div>
          )}

          {catalogSource === 'horus_direct' && horusDirectEnabled ? (
            <div className="p-4 rounded-xl bg-indigo-50/50 dark:bg-indigo-950/20 border border-indigo-200/70 dark:border-indigo-800/50 space-y-4">
              <div className="flex items-start gap-3">
                <Database className="h-5 w-5 text-indigo-600 dark:text-indigo-400 shrink-0 mt-0.5" />
                <div className="text-xs text-indigo-950 dark:text-indigo-200 space-y-1">
                  <p className="font-bold text-[13px]">Conexão Direta Horus Direct Ativa</p>
                  <p>
                    Serão carregados automaticamente: <strong>ISBN</strong>, <strong>Título</strong>,{' '}
                    <strong>Editora</strong>, <strong>Categoria (Gênero)</strong> e o{' '}
                    <strong>Endereço/Gaveta (<code>ITENS_LOCAL.NOM_GAVETA</code>)</strong> do local selecionado acima.
                  </p>
                </div>
              </div>

              <label className="flex items-center gap-2.5 p-3 rounded-xl bg-white dark:bg-slate-900 border border-indigo-200/60 dark:border-indigo-800/60 cursor-pointer">
                <input
                  type="checkbox"
                  checked={onlyWithStock}
                  onChange={(e) => setOnlyWithStock(e.target.checked)}
                  className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 h-4 w-4"
                />
                <div className="text-xs">
                  <span className="font-bold text-slate-800 dark:text-slate-200">
                    Carregar apenas itens com saldo &gt; 0 neste local de estoque
                  </span>
                  <p className="text-slate-500 dark:text-slate-400">
                    Recomendado para acelerar a carga inicial e manter o coletor mobile ultrarrápido. Desmarque para importar todo o acervo ativo do Horus.
                  </p>
                </div>
              </label>
            </div>
          ) : (
            <>
              <div className="p-4 rounded-xl bg-blue-50 dark:bg-blue-950/20 border border-blue-200/60 dark:border-blue-500/20 flex items-start gap-3">
                <Info className="h-5 w-5 text-blue-600 dark:text-blue-400 shrink-0 mt-0.5" />
                <div className="text-xs text-blue-900 dark:text-blue-200 space-y-1">
                  <p className="font-semibold">Colunas aceitas no arquivo (.xlsx ou .csv):</p>
                  <p>
                    <code className="bg-blue-100 dark:bg-blue-900/40 px-1.5 py-0.5 rounded font-bold">ISBN</code> (obrigatório),{' '}
                    <code className="bg-blue-100 dark:bg-blue-900/40 px-1.5 py-0.5 rounded font-bold">Título</code>,{' '}
                    <code className="bg-blue-100 dark:bg-blue-900/40 px-1.5 py-0.5 rounded font-bold">Editora</code>,{' '}
                    <code className="bg-blue-100 dark:bg-blue-900/40 px-1.5 py-0.5 rounded font-bold">Categoria</code>,{' '}
                    <code className="bg-blue-100 dark:bg-blue-900/40 px-1.5 py-0.5 rounded font-bold">Endereço</code> (localização padrão).
                  </p>
                  <p className="text-blue-700 dark:text-blue-300">
                    * Para manter máxima performance e leveza no cache offline dos celulares, não são armazenadas imagens.
                  </p>
                </div>
              </div>

              {!selectedFile ? (
                <label className="flex flex-col items-center justify-center p-8 border-2 border-dashed border-slate-300 dark:border-slate-700 rounded-2xl cursor-pointer hover:border-teal-500 hover:bg-teal-50/20 dark:hover:bg-teal-950/10 transition-colors">
                  <Upload className="h-8 w-8 text-slate-400 mb-2" />
                  <p className="text-sm font-semibold text-slate-700 dark:text-slate-300">
                    Clique para selecionar ou arraste o arquivo aqui
                  </p>
                  <p className="text-xs text-slate-400 mt-1">Suporta arquivos .XLSX ou .CSV (até 10 MB)</p>
                  <input
                    type="file"
                    accept=".xlsx,.csv"
                    className="hidden"
                    onChange={(e) => {
                      if (e.target.files && e.target.files[0]) {
                        const f = e.target.files[0];
                        if (f.size > 10 * 1024 * 1024) {
                          toast.error('O arquivo excede o limite máximo de 10 MB.');
                          return;
                        }
                        setSelectedFile(f);
                      }
                    }}
                  />
                </label>
              ) : (
                <div className="flex items-center justify-between p-4 rounded-xl border border-teal-200 dark:border-teal-500/30 bg-teal-50/50 dark:bg-teal-950/20">
                  <div className="flex items-center gap-3">
                    <FileSpreadsheet className="h-6 w-6 text-teal-600 dark:text-teal-400" />
                    <div>
                      <p className="text-sm font-bold text-slate-800 dark:text-slate-200">{selectedFile.name}</p>
                      <p className="text-xs text-slate-500">{(selectedFile.size / 1024).toFixed(1)} KB</p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedFile(null)}
                    className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              )}
            </>
          )}
        </div>

        {/* Botão Salvar */}
        <div className="flex flex-col sm:flex-row items-center justify-end gap-3 pt-2">
          {loading && loadingStage && (
            <span className="text-xs font-medium text-indigo-600 dark:text-indigo-400 mr-auto">
              {loadingStage}
            </span>
          )}
          <Link
            href="/inventory"
            className="w-full sm:w-auto text-center px-5 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 text-sm font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
          >
            Cancelar
          </Link>
          <button
            type="submit"
            disabled={loading}
            className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-6 py-2.5 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-sm font-bold shadow-sm transition-colors disabled:opacity-50"
          >
            {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Boxes className="h-4 w-4" />}
            {loading ? 'Processando...' : 'Criar Inventário'}
          </button>
        </div>
      </form>
    </div>
  );
}
