/**
 * Drag-and-drop Upload page implementing presign -> PUT (progress & abort) -> complete
 * -> worker validation poll -> create analysis, with strict blob URL cleanup.
 */

import { FileText, Image as ImageIcon, UploadCloud, X } from "lucide-react";
import { type DragEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { AiDisclosureForm, type AiDisclosureValue } from "../components/AiDisclosureForm";
import { getActiveLocale, type SupportedLocale } from "../i18n";
import { formatBytes } from "../i18n/vi";
import {
  ApiError,
  completeUpload,
  createAnalysis,
  getFile,
  presignUpload,
} from "../lib/apiClient";
import { putFileWithProgress, validateFileClientSide } from "../lib/uploadClient";

type UploadStage =
  | "idle"
  | "presigning"
  | "uploading"
  | "completing"
  | "validating"
  | "starting_analysis";

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = window.setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = (): void => {
      window.clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

export function UploadPage(): ReactNode {
  const { t } = useTranslation("upload");
  const navigate = useNavigate();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [contentType, setContentType] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [stage, setStage] = useState<UploadStage>("idle");
  const [progress, setProgress] = useState(0);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [outputLanguage, setOutputLanguage] = useState<SupportedLocale>(getActiveLocale());
  const [disclosure, setDisclosure] = useState<AiDisclosureValue>({
    level: "none",
    tools: "",
    note: "",
  });

  // Always revoke blob URLs to prevent memory leaks.
  useEffect(() => {
    return () => {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const handleFileChosen = (file: File | null): void => {
    setErrorMessage(null);
    if (!file) return;

    const check = validateFileClientSide(file);
    if (!check.ok) {
      setSelectedFile(null);
      setContentType(null);
      setPreviewUrl(null);
      setErrorMessage(check.error);
      return;
    }

    setSelectedFile(file);
    setContentType(check.contentType);
    if (check.isImage) {
      const nextUrl = URL.createObjectURL(file);
      setPreviewUrl(nextUrl);
    } else {
      setPreviewUrl(null);
    }
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>): void => {
    e.preventDefault();
    setIsDragging(false);
    if (stage !== "idle") return;
    const file = e.dataTransfer.files[0] ?? null;
    handleFileChosen(file);
  };

  const clearSelection = (): void => {
    setSelectedFile(null);
    setContentType(null);
    setPreviewUrl(null);
    setErrorMessage(null);
    setProgress(0);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleCancel = (): void => {
    abortRef.current?.abort();
    abortRef.current = null;
    setStage("idle");
    setProgress(0);
    setErrorMessage(t("errors.aborted"));
  };

  const handleStartUpload = async (): Promise<void> => {
    if (!selectedFile || !contentType || stage !== "idle") return;
    setErrorMessage(null);
    setProgress(0);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      setStage("presigning");
      const presigned = await presignUpload({
        filename: selectedFile.name,
        content_type: contentType,
        size_bytes: selectedFile.size,
        ...(disclosure.level
          ? {
              ai_disclosure_level: disclosure.level,
              ai_disclosure_tools:
                disclosure.level !== "none" && disclosure.tools.trim()
                  ? disclosure.tools.trim()
                  : undefined,
              ai_disclosure_note: disclosure.note.trim() || undefined,
            }
          : {}),
      });

      setStage("uploading");
      await putFileWithProgress({
        uploadUrl: presigned.upload_url,
        headers: presigned.headers,
        file: selectedFile,
        onProgress: setProgress,
        signal: controller.signal,
      });

      setStage("completing");
      let fileState = await completeUpload(presigned.file_id);

      setStage("validating");
      const maxAttempts = 60;
      for (let i = 0; i < maxAttempts; i += 1) {
        if (fileState.status === "ready") {
          break;
        }
        if (fileState.status === "rejected") {
          throw new Error(
            fileState.reject_reason || t("errors.rejectedFallback"),
          );
        }
        await sleep(700, controller.signal);
        fileState = await getFile(presigned.file_id, controller.signal);
      }

      if (fileState.status !== "ready") {
        throw new Error(t("errors.validationTimeout"));
      }

      setStage("starting_analysis");
      const analysis = await createAnalysis(presigned.file_id, outputLanguage);
      navigate(`/analyses/${analysis.id}`);
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setErrorMessage(t("errors.aborted"));
      } else if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else if (err instanceof Error) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage(t("errors.uploadFailed"));
      }
      setStage("idle");
    } finally {
      abortRef.current = null;
    }
  };

  const isBusy = stage !== "idle";

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          {t("title")}
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          {t("subtitle")}
        </p>
      </div>

      {errorMessage && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
        >
          {errorMessage}
        </div>
      )}

      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!isBusy) setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        className={`flex flex-col items-center justify-center rounded-2xl border-2 border-dashed p-8 text-center transition ${
          isDragging
            ? "border-indigo-500 bg-indigo-50/70 dark:border-indigo-400 dark:bg-indigo-950/40"
            : "border-slate-300 bg-white dark:border-slate-700 dark:bg-slate-900"
        }`}
      >
        <UploadCloud
          className="h-10 w-10 text-indigo-600 dark:text-indigo-400"
          aria-hidden="true"
        />
        <p className="mt-3 text-base font-semibold text-slate-900 dark:text-white">
          {t("dropzone.prompt")}
        </p>
        <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
          {t("dropzone.hint")}
        </p>

        <input
          ref={fileInputRef}
          id="file-upload-input"
          type="file"
          disabled={isBusy}
          accept=".jpg,.jpeg,.png,.webp,.pdf,.docx,image/jpeg,image/png,image/webp,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          onChange={(e) => handleFileChosen(e.target.files?.[0] ?? null)}
          className="sr-only"
        />
        <label
          htmlFor="file-upload-input"
          className={`mt-4 inline-flex cursor-pointer items-center gap-2 rounded-xl border border-indigo-600 bg-indigo-50 px-4 py-2 text-sm font-semibold text-indigo-700 transition hover:bg-indigo-100 dark:border-indigo-400 dark:bg-indigo-950/60 dark:text-indigo-200 ${
            isBusy ? "pointer-events-none opacity-50" : ""
          }`}
        >
          <span>{t("dropzone.chooseFile")}</span>
        </label>
      </div>

      {selectedFile && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-center gap-3">
              {previewUrl ? (
                <img
                  src={previewUrl}
                  alt={t("dropzone.previewAlt", { filename: selectedFile.name })}
                  className="h-16 w-16 rounded-xl border border-slate-200 object-cover dark:border-slate-700"
                />
              ) : (
                <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 dark:bg-indigo-950 dark:text-indigo-300">
                  {contentType?.startsWith("image/") ? (
                    <ImageIcon className="h-6 w-6" aria-hidden="true" />
                  ) : (
                    <FileText className="h-6 w-6" aria-hidden="true" />
                  )}
                </span>
              )}
              <div>
                <p className="font-semibold text-slate-900 dark:text-white">{selectedFile.name}</p>
                <p className="text-xs text-slate-600 dark:text-slate-400">
                  {formatBytes(selectedFile.size)} • {contentType}
                </p>
              </div>
            </div>

            {!isBusy && (
              <button
                type="button"
                aria-label={t("dropzone.clearAria")}
                onClick={clearSelection}
                className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:hover:bg-slate-800 dark:hover:text-slate-200"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            )}
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 dark:border-slate-800 dark:bg-slate-950">
            <div>
              <label
                htmlFor="upload-output-language"
                className="block text-xs font-semibold text-slate-800 dark:text-slate-200"
              >
                {t("outputLanguage.label")}
              </label>
              <p className="text-xs text-slate-500 dark:text-slate-400">{t("outputLanguage.hint")}</p>
            </div>
            <select
              id="upload-output-language"
              disabled={isBusy}
              value={outputLanguage}
              onChange={(e) => setOutputLanguage(e.target.value === "en" ? "en" : "vi")}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-900 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
            >
              <option value="vi">{t("outputLanguage.vi")}</option>
              <option value="en">{t("outputLanguage.en")}</option>
            </select>
          </div>

          <div className="mt-4">
            <AiDisclosureForm value={disclosure} onChange={setDisclosure} disabled={isBusy} compact />
          </div>

          {isBusy && (
            <div className="mt-4 space-y-2" role="status" aria-live="polite">
              <div className="flex items-center justify-between text-xs font-medium text-slate-700 dark:text-slate-300">
                <span>{t(`stages.${stage}`)}</span>
                {stage === "uploading" && <span className="tabular-nums">{progress}%</span>}
              </div>
              <svg
                viewBox="0 0 100 6"
                preserveAspectRatio="none"
                className="h-2.5 w-full overflow-hidden rounded-full"
                aria-hidden="true"
              >
                <rect
                  x="0"
                  y="0"
                  width="100"
                  height="6"
                  rx="3"
                  className="fill-slate-200 dark:fill-slate-800"
                />
                <rect
                  x="0"
                  y="0"
                  width={stage === "uploading" ? progress : stage === "presigning" ? 15 : 100}
                  height="6"
                  rx="3"
                  className="fill-indigo-600 dark:fill-indigo-400"
                />
              </svg>
            </div>
          )}

          <div className="mt-5 flex flex-wrap items-center justify-end gap-3">
            {isBusy ? (
              <button
                type="button"
                onClick={handleCancel}
                className="rounded-xl border border-rose-300 bg-white px-4 py-2 text-sm font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-800 dark:bg-slate-900 dark:text-rose-300"
              >
                {t("actions.cancelUpload")}
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void handleStartUpload()}
                className="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-700"
              >
                {t("actions.startUpload")}
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
