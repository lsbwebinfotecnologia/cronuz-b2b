'use client';

import React, { useState, useRef } from 'react';
import {
  X,
  Upload,
  FolderOpen,
  FileArchive,
  Image as ImageIcon,
  CheckCircle2,
  AlertTriangle,
  Loader2,
  ShieldCheck,
  StopCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import { getToken, getUser } from '@/lib/auth';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

const MAX_SINGLE_IMAGE_BYTES = 5 * 1024 * 1024; // 5 MB (Regra Mandatória)
const MAX_ZIP_BYTES = 15 * 1024 * 1024; // 15 MB teto absoluto por requisição
const CHUNK_MAX_BYTES = 8 * 1024 * 1024; // 8 MB por lote (margem segura abaixo de 15 MB)
const CHUNK_MAX_FILES = 15; // Máximo de 15 capas por requisição
const ALLOWED_IMAGE_EXTS = ['.jpg', '.jpeg', '.png', '.webp'];

interface BatchSummary {
  savedCount: number;
  linkedCount: number;
  unmatchedCount: number;
  skippedCount: number;
  unmatchedSample: string[];
  skippedSample: { file: string; reason: string }[];
  folder: string;
}

interface DbmBatchCoversModalProps {
  isOpen: boolean;
  onClose: () => void;
  companyId: number;
  onCompleted?: () => void;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function isAllowedImageFile(file: File): boolean {
  const name = file.name.toLowerCase();
  if (name.startsWith('.') || name.startsWith('._')) return false;
  return ALLOWED_IMAGE_EXTS.some((ext) => name.endsWith(ext));
}

export default function DbmBatchCoversModal({
  isOpen,
  onClose,
  companyId,
  onCompleted,
}: DbmBatchCoversModalProps) {
  const [selectedImages, setSelectedImages] = useState<File[]>([]);
  const [selectedZip, setSelectedZip] = useState<File | null>(null);
  const [clientSkipped, setClientSkipped] = useState<{ file: string; reason: string }[]>([]);
  const [onlyExistingProducts, setOnlyExistingProducts] = useState<boolean>(false);

  const [uploading, setUploading] = useState<boolean>(false);
  const [currentBatchIdx, setCurrentBatchIdx] = useState<number>(0);
  const [totalBatches, setTotalBatches] = useState<number>(0);
  const [processedFiles, setProcessedFiles] = useState<number>(0);
  const [summary, setSummary] = useState<BatchSummary | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const cancelRequestedRef = useRef<boolean>(false);
  const folderInputRef = useRef<HTMLInputElement | null>(null);
  const filesInputRef = useRef<HTMLInputElement | null>(null);
  const zipInputRef = useRef<HTMLInputElement | null>(null);

  if (!isOpen) return null;

  const resetSelection = () => {
    setSelectedImages([]);
    setSelectedZip(null);
    setClientSkipped([]);
    setSummary(null);
    setErrorMsg(null);
    setProcessedFiles(0);
    setCurrentBatchIdx(0);
    setTotalBatches(0);
  };

  const handleSelectImageList = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    resetSelection();
    const valid: File[] = [];
    const skipped: { file: string; reason: string }[] = [];

    for (let i = 0; i < fileList.length; i++) {
      const f = fileList[i];
      if (f.name.startsWith('.') || f.name.startsWith('._')) continue;
      if (!isAllowedImageFile(f)) {
        skipped.push({ file: f.name, reason: 'Extensão ignorada (aceitas: JPG, PNG, WEBP)' });
        continue;
      }
      if (f.size > MAX_SINGLE_IMAGE_BYTES) {
        skipped.push({
          file: f.name,
          reason: `Excede o limite máximo de 5 MB (${formatBytes(f.size)})`,
        });
        continue;
      }
      valid.push(f);
    }

    setSelectedImages(valid);
    setClientSkipped(skipped);
    if (valid.length === 0) {
      setErrorMsg('Nenhuma imagem válida (.jpg, .png, .webp até 5 MB) encontrada na seleção.');
    }
  };

  const handleSelectZip = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    resetSelection();
    const f = fileList[0];
    if (!f.name.toLowerCase().endsWith('.zip')) {
      setErrorMsg('Selecione um arquivo .zip válido (para arquivos .rar, extraia a pasta e use "Selecionar Pasta").');
      return;
    }
    if (f.size > MAX_ZIP_BYTES) {
      setErrorMsg(
        `Este arquivo .zip tem ${formatBytes(f.size)} e excede o limite de segurança de 15 MB por envio direto. Descompacte a pasta no seu computador e use o botão "Selecionar Pasta" — o sistema enviará todas as fotos automaticamente em lotes seguros de até 8 MB!`
      );
      return;
    }
    setSelectedZip(f);
  };

  const buildSafeChunks = (files: File[]): File[][] => {
    const chunks: File[][] = [];
    let current: File[] = [];
    let currentSize = 0;

    for (const f of files) {
      if (
        current.length >= CHUNK_MAX_FILES ||
        (current.length > 0 && currentSize + f.size > CHUNK_MAX_BYTES)
      ) {
        chunks.push(current);
        current = [];
        currentSize = 0;
      }
      current.push(f);
      currentSize += f.size;
    }
    if (current.length > 0) {
      chunks.push(current);
    }
    return chunks;
  };

  const handleStartUpload = async () => {
    if (!selectedZip && selectedImages.length === 0) return;

    setUploading(true);
    setErrorMsg(null);
    cancelRequestedRef.current = false;

    const agg: BatchSummary = {
      savedCount: 0,
      linkedCount: 0,
      unmatchedCount: 0,
      skippedCount: clientSkipped.length,
      unmatchedSample: [],
      skippedSample: [...clientSkipped.slice(0, 50)],
      folder: `/uploads/covers/${companyId}/`,
    };
    setSummary({ ...agg });

    const token = getToken();
    const user = getUser();
    const effCompanyId = companyId || user?.company_id;

    try {
      if (selectedZip) {
        setTotalBatches(1);
        setCurrentBatchIdx(1);
        const fd = new FormData();
        fd.append('zip_file', selectedZip);
        if (effCompanyId) fd.append('company_id', String(effCompanyId));
        fd.append('only_existing_products', String(onlyExistingProducts));

        const res = await fetch(`${API_URL}/upload/covers/batch`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
          body: fd,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || `Erro HTTP ${res.status} ao importar ZIP.`);
        }
        agg.savedCount += Number(data.saved_count || 0);
        agg.linkedCount += Number(data.linked_count || 0);
        agg.unmatchedCount += Number(data.unmatched_count || 0);
        agg.skippedCount += Number(data.skipped_count || 0);
        agg.folder = data.folder || agg.folder;
        if (Array.isArray(data.unmatched_isbns)) {
          agg.unmatchedSample = [...agg.unmatchedSample, ...data.unmatched_isbns].slice(0, 80);
        }
        if (Array.isArray(data.skipped_files)) {
          agg.skippedSample = [...agg.skippedSample, ...data.skipped_files].slice(0, 50);
        }
        setSummary({ ...agg });
        setProcessedFiles(agg.savedCount + agg.skippedCount);
      } else {
        const chunks = buildSafeChunks(selectedImages);
        setTotalBatches(chunks.length);
        let doneFiles = 0;

        for (let idx = 0; idx < chunks.length; idx++) {
          if (cancelRequestedRef.current) {
            toast.info('Importação interrompida pelo usuário. Os lotes já enviados foram salvos.');
            break;
          }
          setCurrentBatchIdx(idx + 1);
          const batch = chunks[idx];
          const fd = new FormData();
          for (const file of batch) {
            fd.append('files', file, file.name);
          }
          if (effCompanyId) fd.append('company_id', String(effCompanyId));
          fd.append('only_existing_products', String(onlyExistingProducts));

          const res = await fetch(`${API_URL}/upload/covers/batch`, {
            method: 'POST',
            headers: { Authorization: `Bearer ${token}` },
            body: fd,
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            throw new Error(data.detail || `Erro HTTP ${res.status} no lote ${idx + 1}.`);
          }

          agg.savedCount += Number(data.saved_count || 0);
          agg.linkedCount += Number(data.linked_count || 0);
          agg.unmatchedCount += Number(data.unmatched_count || 0);
          agg.skippedCount += Number(data.skipped_count || 0);
          agg.folder = data.folder || agg.folder;
          if (Array.isArray(data.unmatched_isbns)) {
            agg.unmatchedSample = [...agg.unmatchedSample, ...data.unmatched_isbns].slice(0, 80);
          }
          if (Array.isArray(data.skipped_files)) {
            agg.skippedSample = [...agg.skippedSample, ...data.skipped_files].slice(0, 50);
          }

          doneFiles += batch.length;
          setProcessedFiles(doneFiles);
          setSummary({ ...agg });
        }
      }

      if (!cancelRequestedRef.current) {
        toast.success(
          `${agg.savedCount} capa(s) salva(s) e ${agg.linkedCount} produto(s) vinculado(s) automaticamente!`
        );
      }
      if (onCompleted) {
        onCompleted();
      }
    } catch (err: any) {
      const msg = err?.message || 'Erro durante a importação em lote de capas.';
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setUploading(false);
    }
  };

  const totalSelectedBytes = selectedImages.reduce((acc, f) => acc + f.size, 0);
  const estimatedChunks = selectedImages.length > 0 ? buildSafeChunks(selectedImages).length : selectedZip ? 1 : 0;
  const progressPct =
    selectedZip
      ? uploading
        ? 60
        : summary
          ? 100
          : 0
      : selectedImages.length > 0
        ? Math.min(100, Math.round((processedFiles / selectedImages.length) * 100))
        : 0;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-slate-950/65 backdrop-blur-xs">
      <div className="w-full max-w-2xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-2xl flex flex-col max-h-[92vh] overflow-hidden animate-in fade-in zoom-in-95 duration-150">
        {/* Cabeçalho */}
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950/40">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-indigo-100 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300">
              <ImageIcon className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-white leading-tight">
                Importar Capas por ISBN em Lote
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Pasta padronizada: <span className="font-mono font-semibold">/uploads/covers/{companyId}/&lt;ISBN&gt;.jpg</span> (600×900px)
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={uploading}
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200/70 dark:hover:bg-slate-800 disabled:opacity-40 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Corpo */}
        <div className="p-5 space-y-4 overflow-y-auto text-[13px]">
          {/* Banner de Regras de Segurança & Como Usar */}
          <div className="rounded-xl border border-indigo-200/70 dark:border-indigo-900/60 bg-indigo-50/60 dark:bg-indigo-950/30 p-3 flex items-start gap-2.5 text-xs text-indigo-950 dark:text-indigo-200">
            <ShieldCheck className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0 mt-0.5" />
            <div className="space-y-1">
              <p className="font-semibold">
                Nomeie cada foto com o ISBN do livro (ex.: <span className="font-mono">9786560920002.jpg</span>). O sistema valida, redimensiona (600×900px) e vincula automaticamente ao cadastro DBM.
              </p>
              <p className="text-indigo-800/80 dark:text-indigo-300/80">
                Limite de <strong>5 MB por imagem</strong>. Para arquivos grandes (como <strong>.rar</strong> ou <strong>.zip &gt; 15 MB</strong>), descompacte a pasta no computador e clique em <strong>Selecionar Pasta</strong> — o envio ocorre automaticamente em lotes seguros de até 8 MB.
              </p>
            </div>
          </div>

          {/* 3 Botões de Origem */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
            {/* 1. Selecionar Pasta Completa (Ideal para 400+ fotos descompactadas) */}
            <button
              type="button"
              disabled={uploading}
              onClick={() => folderInputRef.current?.click()}
              className="flex flex-col items-center justify-center gap-1.5 rounded-xl border-2 border-dashed border-indigo-300 dark:border-indigo-700 bg-indigo-50/40 hover:bg-indigo-50 dark:bg-indigo-950/20 dark:hover:bg-indigo-950/40 p-4 text-center transition-colors disabled:opacity-50 cursor-pointer"
            >
              <FolderOpen className="w-6 h-6 text-indigo-600 dark:text-indigo-400" />
              <span className="text-[13px] font-bold text-slate-900 dark:text-white">Selecionar Pasta</span>
              <span className="text-xs text-slate-500">Envia centenas de fotos em lotes</span>
            </button>

            {/* 2. Selecionar Múltiplas Fotos */}
            <button
              type="button"
              disabled={uploading}
              onClick={() => filesInputRef.current?.click()}
              className="flex flex-col items-center justify-center gap-1.5 rounded-xl border-2 border-dashed border-slate-300 dark:border-slate-700 bg-slate-50/60 hover:bg-slate-100/70 dark:bg-slate-950/40 dark:hover:bg-slate-800/50 p-4 text-center transition-colors disabled:opacity-50 cursor-pointer"
            >
              <ImageIcon className="w-6 h-6 text-emerald-600 dark:text-emerald-400" />
              <span className="text-[13px] font-bold text-slate-900 dark:text-white">Múltiplas Fotos</span>
              <span className="text-xs text-slate-500">JPG, PNG ou WEBP (até 5 MB cada)</span>
            </button>

            {/* 3. Enviar ZIP até 15 MB */}
            <button
              type="button"
              disabled={uploading}
              onClick={() => zipInputRef.current?.click()}
              className="flex flex-col items-center justify-center gap-1.5 rounded-xl border-2 border-dashed border-slate-300 dark:border-slate-700 bg-slate-50/60 hover:bg-slate-100/70 dark:bg-slate-950/40 dark:hover:bg-slate-800/50 p-4 text-center transition-colors disabled:opacity-50 cursor-pointer"
            >
              <FileArchive className="w-6 h-6 text-amber-600 dark:text-amber-400" />
              <span className="text-[13px] font-bold text-slate-900 dark:text-white">Arquivo .ZIP</span>
              <span className="text-xs text-slate-500">Direto até 15 MB</span>
            </button>
          </div>

          {/* Inputs Ocultos */}
          <input
            ref={folderInputRef}
            type="file"
            multiple
            // @ts-expect-error webkitdirectory is supported in Chromium/Safari/Firefox
            webkitdirectory=""
            directory=""
            className="hidden"
            onChange={(e) => {
              handleSelectImageList(e.target.files);
              e.target.value = '';
            }}
          />
          <input
            ref={filesInputRef}
            type="file"
            multiple
            accept=".jpg,.jpeg,.png,.webp"
            className="hidden"
            onChange={(e) => {
              handleSelectImageList(e.target.files);
              e.target.value = '';
            }}
          />
          <input
            ref={zipInputRef}
            type="file"
            accept=".zip"
            className="hidden"
            onChange={(e) => {
              handleSelectZip(e.target.files);
              e.target.value = '';
            }}
          />

          {/* Opção de Vínculo */}
          <label className="flex items-center gap-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950/60 px-3.5 py-2.5 cursor-pointer">
            <input
              type="checkbox"
              disabled={uploading}
              checked={onlyExistingProducts}
              onChange={(e) => setOnlyExistingProducts(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
            />
            <div>
              <div className="text-xs font-bold text-slate-800 dark:text-slate-200">
                Salvar apenas ISBNs que já existem no cadastro DBM
              </div>
              <div className="text-xs text-slate-500">
                Desmarcado = salva todas na pasta oficial da editora (já prontas para novos cadastros) e vincula todos os produtos existentes.
              </div>
            </div>
          </label>

          {/* Resumo da Seleção */}
          {(selectedImages.length > 0 || selectedZip) && (
            <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950/60 p-3.5 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-[13px] font-bold text-slate-900 dark:text-white">
                  {selectedZip ? (
                    <>ZIP selecionado: {selectedZip.name} ({formatBytes(selectedZip.size)})</>
                  ) : (
                    <>
                      {selectedImages.length.toLocaleString('pt-BR')} imagem(ns) pronta(s) •{' '}
                      {formatBytes(totalSelectedBytes)}
                    </>
                  )}
                </div>
                <span className="rounded-lg bg-indigo-100 dark:bg-indigo-950 px-2.5 py-0.5 text-xs font-bold text-indigo-700 dark:text-indigo-300">
                  {estimatedChunks} {estimatedChunks === 1 ? 'lote seguro' : 'lotes seguros'}
                </span>
              </div>

              {clientSkipped.length > 0 && (
                <p className="text-xs text-amber-700 dark:text-amber-400">
                  {clientSkipped.length} arquivo(s) ignorado(s) antes do envio (extensão inválida ou &gt; 5 MB).
                </p>
              )}

              {/* Barra de Progresso */}
              {(uploading || summary) && (
                <div className="space-y-1.5 pt-1">
                  <div className="flex items-center justify-between text-xs font-semibold text-slate-600 dark:text-slate-300">
                    <span>
                      {uploading
                        ? `Enviando lote ${currentBatchIdx} de ${totalBatches}...`
                        : 'Processamento concluído'}
                    </span>
                    <span className="font-mono">{progressPct}%</span>
                  </div>
                  <div className="h-2.5 w-full rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                    <div
                      className="h-full bg-indigo-600 transition-all duration-300"
                      style={{ width: `${progressPct}%` }}
                    />
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Erro */}
          {errorMsg && (
            <div className="rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 p-3 flex items-start gap-2 text-xs text-rose-800 dark:text-rose-200">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-rose-600" />
              <span>{errorMsg}</span>
            </div>
          )}

          {/* Resultado Consolidado */}
          {summary && (
            <div className="rounded-xl border border-emerald-200 dark:border-emerald-900 bg-emerald-50/70 dark:bg-emerald-950/30 p-3.5 space-y-2.5">
              <div className="flex items-center gap-2 text-xs font-bold text-emerald-900 dark:text-emerald-200">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                <span>Resumo da Importação ({summary.folder})</span>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center">
                <div className="rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-2">
                  <div className="text-base font-bold font-mono text-indigo-700 dark:text-indigo-300">
                    {summary.savedCount}
                  </div>
                  <div className="text-xs text-slate-500">Salvas na Pasta</div>
                </div>
                <div className="rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-2">
                  <div className="text-base font-bold font-mono text-emerald-700 dark:text-emerald-300">
                    {summary.linkedCount}
                  </div>
                  <div className="text-xs text-slate-500">Vinculadas DBM</div>
                </div>
                <div className="rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-2">
                  <div className="text-base font-bold font-mono text-amber-700 dark:text-amber-300">
                    {summary.unmatchedCount}
                  </div>
                  <div className="text-xs text-slate-500">ISBN sem Item</div>
                </div>
                <div className="rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-2">
                  <div className="text-base font-bold font-mono text-slate-700 dark:text-slate-300">
                    {summary.skippedCount}
                  </div>
                  <div className="text-xs text-slate-500">Ignoradas</div>
                </div>
              </div>

              {summary.unmatchedSample.length > 0 && (
                <div className="text-xs text-slate-600 dark:text-slate-400">
                  <strong>Amostra de ISBNs ainda não cadastrados no DBM:</strong>{' '}
                  <span className="font-mono">
                    {summary.unmatchedSample.slice(0, 12).join(', ')}
                    {summary.unmatchedCount > 12 ? ` (+${summary.unmatchedCount - 12})` : ''}
                  </span>
                </div>
              )}

              {summary.skippedSample.length > 0 && (
                <div className="text-xs text-rose-700 dark:text-rose-300 space-y-0.5 max-h-24 overflow-y-auto">
                  {summary.skippedSample.slice(0, 10).map((sk, idx) => (
                    <div key={idx}>
                      • <span className="font-mono">{sk.file}</span>: {sk.reason}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Rodapé */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/40">
          <button
            type="button"
            disabled={uploading}
            onClick={onClose}
            className="rounded-xl border border-slate-200 dark:border-slate-700 px-3.5 py-2 text-[13px] font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 cursor-pointer"
          >
            Fechar
          </button>

          <div className="flex items-center gap-2">
            {uploading ? (
              <button
                type="button"
                onClick={() => {
                  cancelRequestedRef.current = true;
                }}
                className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 px-4 py-2 text-[13px] font-semibold text-white cursor-pointer"
              >
                <StopCircle className="w-4 h-4" />
                <span>Parar após lote atual</span>
              </button>
            ) : (
              <button
                type="button"
                disabled={!selectedZip && selectedImages.length === 0}
                onClick={handleStartUpload}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 px-4 py-2 text-[13px] font-semibold text-white shadow-xs cursor-pointer"
              >
                <Upload className="w-4 h-4" />
                <span>Iniciar Importação de Capas</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
