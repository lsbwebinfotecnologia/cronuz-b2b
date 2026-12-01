'use client';

import React, { useState, useEffect, useRef } from 'react';
import {
  FileText,
  X,
  Bold,
  Italic,
  Underline,
  List,
  ListOrdered,
  Eraser,
  Download,
  ExternalLink,
  Loader2,
  Settings2,
  Save,
  BookOpen,
  AlignLeft,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken, getUser } from '@/lib/auth';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export interface DbmPdfCatalogConfig {
  website: string;
  email: string;
  phone: string;
  city: string;
  default_intro_html: string;
}

export const DEFAULT_DBM_PDF_CATALOG_CONFIG: DbmPdfCatalogConfig = {
  website: '',
  email: '',
  phone: '',
  city: 'São Paulo',
  default_intro_html: '',
};

export interface DbmCatalogPdfOrderItem {
  isbn: string;
  title: string;
  coverPrice: number;
  approvedQty: number;
  discountPercent: number;
}

interface DbmCatalogPdfModalProps {
  isOpen: boolean;
  onClose: () => void;
  onOpenSettings: () => void;
  customerName: string;
  proposalSubject: string;
  items: DbmCatalogPdfOrderItem[];
  pdfConfig: DbmPdfCatalogConfig;
  onSaveDefaultIntro?: (html: string) => Promise<void> | void;
}

export default function DbmCatalogPdfModal({
  isOpen,
  onClose,
  onOpenSettings,
  customerName,
  proposalSubject,
  items,
  pdfConfig,
  onSaveDefaultIntro,
}: DbmCatalogPdfModalProps) {
  const [headerTitle, setHeaderTitle] = useState<string>('');
  const [city, setCity] = useState<string>('São Paulo');
  const [includeIntroText, setIncludeIntroText] = useState<boolean>(false);
  const [introHtml, setIntroHtml] = useState<string>('');
  const [showTotals, setShowTotals] = useState<boolean>(true);
  const [showOrderQuantities, setShowOrderQuantities] = useState<boolean>(false);
  const [isGenerating, setIsGenerating] = useState<boolean>(false);
  const [isSavingIntro, setIsSavingIntro] = useState<boolean>(false);

  const editorRef = useRef<HTMLDivElement | null>(null);

  // Inicializa campos ao abrir o modal
  useEffect(() => {
    if (!isOpen) return;
    setHeaderTitle(customerName || proposalSubject || 'Catálogo');
    setCity(pdfConfig.city || 'São Paulo');
    const savedIntro = pdfConfig.default_intro_html || '';
    setIntroHtml(savedIntro);
    // Sincroniza innerHTML quando o editor estiver montado
    setTimeout(() => {
      if (editorRef.current) {
        editorRef.current.innerHTML = savedIntro;
      }
    }, 30);
  }, [isOpen, customerName, proposalSubject, pdfConfig.city, pdfConfig.default_intro_html]);

  // Quando marca o checkbox de incluir texto, garante que o editor recebe o HTML atual
  useEffect(() => {
    if (isOpen && includeIntroText && editorRef.current) {
      if (!editorRef.current.innerHTML && introHtml) {
        editorRef.current.innerHTML = introHtml;
      }
    }
  }, [isOpen, includeIntroText, introHtml]);

  if (!isOpen) return null;

  const execFormat = (cmd: string, value?: string) => {
    if (!editorRef.current) return;
    editorRef.current.focus();
    try {
      document.execCommand(cmd, false, value);
      setIntroHtml(editorRef.current.innerHTML);
    } catch {
      // ignora se navegador bloquear
    }
  };

  const handleSaveDefaultIntro = async () => {
    if (!onSaveDefaultIntro) return;
    const currentHtml = editorRef.current ? editorRef.current.innerHTML : introHtml;
    setIntroHtml(currentHtml);
    setIsSavingIntro(true);
    try {
      await onSaveDefaultIntro(currentHtml);
      toast.success('Texto introdutório salvo como padrão para próximos PDFs!');
    } catch {
      toast.error('Erro ao salvar texto padrão.');
    } finally {
      setIsSavingIntro(false);
    }
  };

  const handleGeneratePdf = async (downloadMode: 'OPEN' | 'DOWNLOAD') => {
    if (items.length === 0) {
      toast.error('Adicione ao menos um livro no pedido para gerar o PDF Catálogo.');
      return;
    }

    const finalIntroHtml = includeIntroText
      ? (editorRef.current ? editorRef.current.innerHTML : introHtml)
      : '';

    setIsGenerating(true);
    try {
      const token = getToken();
      const user = getUser();
      const res = await fetch(`${API_URL}/dbm/proposals-desk/catalog-pdf`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          company_id: user?.company_id || null,
          header_title: headerTitle.trim() || customerName || proposalSubject || 'Catálogo',
          city: city.trim() || pdfConfig.city || 'São Paulo',
          footer_website: pdfConfig.website || '',
          footer_email: pdfConfig.email || '',
          footer_phone: pdfConfig.phone || '',
          include_intro_text: includeIntroText,
          intro_html: finalIntroHtml,
          show_totals: showTotals,
          show_order_quantities: showOrderQuantities,
          items: items.map((it) => ({
            isbn: it.isbn,
            title: it.title,
            cover_price: Number(it.coverPrice || 0),
            qty: Number(it.approvedQty || 0),
            discount_pct: Number(it.discountPercent || 0),
          })),
        }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Erro HTTP ${res.status} ao gerar PDF Catálogo.`);
      }

      const blob = await res.blob();
      const cd = res.headers.get('Content-Disposition') || '';
      const match = cd.match(/filename="?([^"]+)"?/i);
      const filename = match?.[1] || 'Catalogo_DBM.pdf';
      const blobUrl = window.URL.createObjectURL(blob);

      if (downloadMode === 'OPEN') {
        window.open(blobUrl, '_blank', 'noopener,noreferrer');
        setTimeout(() => window.URL.revokeObjectURL(blobUrl), 60000);
        toast.success('PDF Catálogo gerado e aberto em nova aba!');
      } else {
        const a = document.createElement('a');
        a.href = blobUrl;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => window.URL.revokeObjectURL(blobUrl), 15000);
        toast.success(`PDF "${filename}" baixado com sucesso!`);
      }
    } catch (err: any) {
      toast.error(err?.message || 'Erro ao gerar PDF Catálogo.');
    } finally {
      setIsGenerating(false);
    }
  };

  const totalPieces = items.reduce((acc, it) => acc + Number(it.approvedQty || 0), 0);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-slate-950/65 backdrop-blur-xs">
      <div className="w-full max-w-2xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-2xl flex flex-col max-h-[92vh] overflow-hidden animate-in fade-in zoom-in-95 duration-150">
        {/* Cabeçalho do Modal */}
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-indigo-100 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300">
              <BookOpen className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-white leading-tight">
                Gerar Relatório PDF — Catálogo Editorial (A4)
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {items.length} {items.length === 1 ? 'título' : 'títulos'} no pedido • {totalPieces} exemplares
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200/70 dark:hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Corpo com Rolagem */}
        <div className="p-5 space-y-4 overflow-y-auto text-[13px]">
          {/* 1. Cabeçalho da Folha A4 */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="sm:col-span-2 space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <label className="text-xs font-bold text-slate-700 dark:text-slate-300">
                  Título no Topo Direito do PDF
                </label>
                <div className="flex items-center gap-1">
                  {customerName && (
                    <button
                      type="button"
                      onClick={() => setHeaderTitle(customerName)}
                      className="rounded-md bg-slate-100 hover:bg-indigo-100 dark:bg-slate-800 dark:hover:bg-indigo-950 px-2 py-0.5 text-xs font-semibold text-slate-600 hover:text-indigo-700 dark:text-slate-300 cursor-pointer"
                    >
                      Cliente
                    </button>
                  )}
                  {proposalSubject && (
                    <button
                      type="button"
                      onClick={() => setHeaderTitle(proposalSubject)}
                      className="rounded-md bg-slate-100 hover:bg-indigo-100 dark:bg-slate-800 dark:hover:bg-indigo-950 px-2 py-0.5 text-xs font-semibold text-slate-600 hover:text-indigo-700 dark:text-slate-300 cursor-pointer"
                    >
                      Assunto
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setHeaderTitle('Lançamentos')}
                    className="rounded-md bg-slate-100 hover:bg-indigo-100 dark:bg-slate-800 dark:hover:bg-indigo-950 px-2 py-0.5 text-xs font-semibold text-slate-600 hover:text-indigo-700 dark:text-slate-300 cursor-pointer"
                  >
                    Lançamentos
                  </button>
                </div>
              </div>
              <input
                type="text"
                value={headerTitle}
                onChange={(e) => setHeaderTitle(e.target.value)}
                placeholder="Ex: WMF Paulista A ou Lançamentos"
                className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-[13px] font-medium text-slate-900 dark:text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-bold text-slate-700 dark:text-slate-300 block">
                Cidade (Data)
              </label>
              <input
                type="text"
                value={city}
                onChange={(e) => setCity(e.target.value)}
                placeholder="São Paulo"
                className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-[13px] font-medium text-slate-900 dark:text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          {/* 2. Opção: Modelo com Texto Introdutório no Topo (Editor Rich Text) */}
          <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-950/50 p-3.5 space-y-3">
            <label className="flex items-start gap-2.5 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={includeIntroText}
                onChange={(e) => setIncludeIntroText(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
              />
              <div>
                <div className="text-[13px] font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                  <AlignLeft className="w-3.5 h-3.5 text-indigo-600" />
                  Gerar relatório com texto introdutório no topo (Modelo Carta / Lançamentos)
                </div>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                  Insere o texto formatado logo abaixo do cabeçalho e antes da lista de livros (negrito, itálico, sublinhado e listas).
                </p>
              </div>
            </label>

            {includeIntroText && (
              <div className="space-y-2 pt-1">
                {/* Barra de Formatação Rich Text */}
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-t-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1.5">
                  <div className="flex flex-wrap items-center gap-1">
                    <button
                      type="button"
                      onMouseDown={(e) => {
                        e.preventDefault();
                        execFormat('bold');
                      }}
                      className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 cursor-pointer"
                      title="Negrito (Ctrl+B)"
                    >
                      <Bold className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onMouseDown={(e) => {
                        e.preventDefault();
                        execFormat('italic');
                      }}
                      className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 cursor-pointer"
                      title="Itálico (Ctrl+I)"
                    >
                      <Italic className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onMouseDown={(e) => {
                        e.preventDefault();
                        execFormat('underline');
                      }}
                      className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 cursor-pointer"
                      title="Sublinhado (Ctrl+U)"
                    >
                      <Underline className="w-4 h-4" />
                    </button>

                    <div className="h-4 w-px bg-slate-200 dark:bg-slate-700 mx-1" />

                    <button
                      type="button"
                      onMouseDown={(e) => {
                        e.preventDefault();
                        execFormat('insertUnorderedList');
                      }}
                      className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 cursor-pointer"
                      title="Lista com marcadores"
                    >
                      <List className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onMouseDown={(e) => {
                        e.preventDefault();
                        execFormat('insertOrderedList');
                      }}
                      className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 cursor-pointer"
                      title="Lista numerada"
                    >
                      <ListOrdered className="w-4 h-4" />
                    </button>

                    <div className="h-4 w-px bg-slate-200 dark:bg-slate-700 mx-1" />

                    <button
                      type="button"
                      onMouseDown={(e) => {
                        e.preventDefault();
                        execFormat('removeFormat');
                      }}
                      className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500 dark:text-slate-400 cursor-pointer"
                      title="Limpar formatação da seleção"
                    >
                      <Eraser className="w-4 h-4" />
                    </button>
                  </div>

                  {onSaveDefaultIntro && (
                    <button
                      type="button"
                      disabled={isSavingIntro}
                      onClick={handleSaveDefaultIntro}
                      className="inline-flex items-center gap-1 rounded-lg bg-slate-100 hover:bg-indigo-100 dark:bg-slate-800 dark:hover:bg-indigo-950 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:text-indigo-700 dark:text-slate-300 cursor-pointer"
                      title="Salva este texto como modelo padrão do Seller"
                    >
                      <Save className="w-3.5 h-3.5" />
                      <span>{isSavingIntro ? 'Salvando...' : 'Salvar texto padrão'}</span>
                    </button>
                  )}
                </div>

                {/* Área Editável Rich Text */}
                <div
                  ref={editorRef}
                  contentEditable
                  suppressContentEditableWarning
                  onInput={() => {
                    if (editorRef.current) {
                      setIntroHtml(editorRef.current.innerHTML);
                    }
                  }}
                  data-placeholder="Olá! Tudo bem? Seguem abaixo os títulos selecionados..."
                  className="min-h-[130px] max-h-[240px] overflow-y-auto rounded-b-xl border border-t-0 border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 p-3 text-[13px] leading-relaxed text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500/40 -mt-2 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5"
                />
              </div>
            )}
          </div>

          {/* 3. Opções de Totalizadores e Quantidades */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <label className="flex items-center gap-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950/60 px-3 py-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={showTotals}
                onChange={(e) => setShowTotals(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
              />
              <div>
                <div className="text-xs font-bold text-slate-800 dark:text-slate-200">
                  Exibir quadro de Totalizadores
                </div>
                <div className="text-xs text-slate-500">Títulos, exemplares, capa e líquido</div>
              </div>
            </label>

            <label className="flex items-center gap-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950/60 px-3 py-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={showOrderQuantities}
                onChange={(e) => setShowOrderQuantities(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
              />
              <div>
                <div className="text-xs font-bold text-slate-800 dark:text-slate-200">
                  Mostrar Qtd e Desconto por livro
                </div>
                <div className="text-xs text-slate-500">Desmarcado = visual catálogo puro</div>
              </div>
            </label>
          </div>

          {/* 4. Prévia do Rodapé A4 (4 Colunas configuradas no Seller) */}
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60 p-3 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                Rodapé da Folha A4 (4 Colunas)
              </span>
              <button
                type="button"
                onClick={() => {
                  onClose();
                  onOpenSettings();
                }}
                className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 hover:text-indigo-700 dark:text-indigo-400 cursor-pointer"
              >
                <Settings2 className="w-3.5 h-3.5" />
                <span>Editar nas Configurações</span>
              </button>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1.5 border-t border-slate-200 dark:border-slate-800 text-xs">
              <div className="truncate text-slate-700 dark:text-slate-300" title={pdfConfig.website}>
                <span className="text-slate-400 block">Site:</span>
                <strong>{pdfConfig.website || '(não configurado)'}</strong>
              </div>
              <div className="truncate text-slate-700 dark:text-slate-300" title={pdfConfig.email}>
                <span className="text-slate-400 block">E-mail:</span>
                <strong>{pdfConfig.email || '(não configurado)'}</strong>
              </div>
              <div className="truncate text-slate-700 dark:text-slate-300" title={pdfConfig.phone}>
                <span className="text-slate-400 block">Telefone:</span>
                <strong>{pdfConfig.phone || '(não configurado)'}</strong>
              </div>
              <div className="sm:text-right text-slate-700 dark:text-slate-300">
                <span className="text-slate-400 block">Paginação:</span>
                <strong>Página 1 de N</strong>
              </div>
            </div>
          </div>
        </div>

        {/* Rodapé de Ações */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-slate-200 dark:border-slate-700 px-3.5 py-2 text-[13px] font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
          >
            Cancelar
          </button>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={isGenerating || items.length === 0}
              onClick={() => handleGeneratePdf('DOWNLOAD')}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 hover:bg-slate-50 dark:hover:bg-slate-700 disabled:opacity-50 px-3.5 py-2 text-[13px] font-semibold text-slate-700 dark:text-slate-200 cursor-pointer"
            >
              <Download className="w-4 h-4" />
              <span>Baixar .PDF</span>
            </button>

            <button
              type="button"
              disabled={isGenerating || items.length === 0}
              onClick={() => handleGeneratePdf('OPEN')}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 px-4 py-2 text-[13px] font-semibold text-white shadow-xs cursor-pointer"
            >
              {isGenerating ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>Gerando PDF...</span>
                </>
              ) : (
                <>
                  <FileText className="w-4 h-4" />
                  <span>Gerar PDF Catálogo</span>
                  <ExternalLink className="w-3.5 h-3.5 opacity-80" />
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
