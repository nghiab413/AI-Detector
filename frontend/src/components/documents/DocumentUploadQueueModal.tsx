/**
 * Stitch S06 Multi-File Drag & Drop Upload Queue Modal:
 * - Client-side validation (MIME, size, optional Campaign policy & open window)
 * - Chunks valid files in batches <= 20 via POST /documents/upload-init
 * - Concurrent PUT uploads (max 4 in-flight) with per-file AbortController cancellation & progress
 * - Zero inline `style` attributes (progress width via discrete Tailwind classes)
 */

import {
  AlertTriangle,
  CheckCircle2,
  CloudUpload,
  FileWarning,
  Loader2,
  RotateCcw,
  Trash2,
  X,
} from "lucide-react";
import { type DragEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { formatBytes, translateErrorCode } from "../../i18n/vi";
import {
  ApiError,
  completeDocumentVersionUpload,
  initDocumentsBatchUpload,
} from "../../lib/apiClient";
import { putFileWithProgress, validateFileClientSide } from "../../lib/uploadClient";
import type { CampaignOut, FolderOut } from "../../schemas/api";
import { AiDisclosureForm, type AiDisclosureValue } from "../AiDisclosureForm";

const MAX_QUEUE_FILES = 50;
const INIT_BATCH_SIZE = 20;
const MAX_CONCURRENT_PUTS = 4;

type QueueItemState =
  | "queued"
  | "initializing"
  | "uploading"
  | "completing"
  | "done"
  | "failed"
  | "cancelled";

interface UploadQueueItem {
  localId: string;
  file: File;
  contentType: string;
  progress: number;
  state: QueueItemState;
  errorMsg: string | null;
}

interface DocumentUploadQueueModalProps {
  open: boolean;
  workspaceId: string;
  folders: readonly FolderOut[];
  campaigns: readonly CampaignOut[];
  defaultFolderId: string | null;
  defaultCampaignId: string | null;
  initialFiles?: File[];
  onClose: () => void;
  onUploaded: (completedCount: number) => Promise<void> | void;
}

function progressWidthClass(percent: number): string {
  if (percent >= 98) return "w-full";
  if (percent >= 88) return "w-11/12";
  if (percent >= 78) return "w-5/6";
  if (percent >= 70) return "w-3/4";
  if (percent >= 62) return "w-2/3";
  if (percent >= 48) return "w-1/2";
  if (percent >= 32) return "w-1/3";
  if (percent >= 22) return "w-1/4";
  if (percent >= 12) return "w-1/6";
  if (percent > 0) return "w-1/12";
  return "w-0";
}

function makeLocalId(file: File, seq: number): string {
  return `${file.name}:${file.size}:${seq}:${Date.now()}`;
}

export function DocumentUploadQueueModal({
  open,
  workspaceId,
  folders,
  campaigns,
  defaultFolderId,
  defaultCampaignId,
  initialFiles,
  onClose,
  onUploaded,
}: DocumentUploadQueueModalProps): ReactNode {
  const { t } = useTranslation(["documents", "common", "errors"]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const controllersRef = useRef<Map<string, AbortController>>(new Map());
  const seqRef = useRef(0);

  const [campaignId, setCampaignId] = useState<string>(defaultCampaignId ?? "");
  const [folderId, setFolderId] = useState<string>(defaultFolderId ?? "");
  const [items, setItems] = useState<UploadQueueItem[]>([]);
  const [dragActive, setDragActive] = useState(false);
  const [running, setRunning] = useState(false);
  const [queueWarning, setQueueWarning] = useState<string | null>(null);
  const [disclosure, setDisclosure] = useState<AiDisclosureValue>({
    level: null,
    tools: "",
    note: "",
  });

  const selectedCampaign = useMemo(
    () => campaigns.find((c) => c.id === campaignId) ?? null,
    [campaigns, campaignId],
  );
  const disclosureRequired = Boolean(selectedCampaign?.require_ai_disclosure);
  const disclosureMissing = disclosureRequired && disclosure.level === null;

  useEffect(() => {
    if (open) {
      setCampaignId(defaultCampaignId ?? "");
      setFolderId(defaultFolderId ?? "");
      setQueueWarning(null);
      setDisclosure({ level: null, tools: "", note: "" });
    }
  }, [open, defaultCampaignId, defaultFolderId]);

  const validateForTarget = (file: File): { ok: true; contentType: string } | { ok: false; error: string } => {
    const base = validateFileClientSide(file);
    if (!base.ok) {
      return base;
    }
    if (selectedCampaign) {
      if (selectedCampaign.status !== "open") {
        return { ok: false, error: t("upload.campaignClosedWarning", { ns: "documents" }) };
      }
      if (!selectedCampaign.allowed_mime_types.includes(base.contentType)) {
        return { ok: false, error: t("codes.DOCUMENT_MIME_NOT_ALLOWED", { ns: "errors" }) };
      }
      const maxCampaignBytes = selectedCampaign.max_file_size_mb * 1024 * 1024;
      if (file.size > maxCampaignBytes) {
        return { ok: false, error: t("codes.DOCUMENT_SIZE_EXCEEDED", { ns: "errors" }) };
      }
    }
    return { ok: true, contentType: base.contentType };
  };

  const enqueueFiles = (incoming: FileList | File[]): void => {
    const incomingArr = Array.from(incoming);
    if (incomingArr.length === 0) return;

    setItems((prev) => {
      const available = MAX_QUEUE_FILES - prev.length;
      if (available <= 0) {
        setQueueWarning(t("upload.tooManyQueued", { ns: "documents" }));
        return prev;
      }
      if (incomingArr.length > available) {
        setQueueWarning(t("upload.tooManyQueued", { ns: "documents" }));
      } else {
        setQueueWarning(null);
      }
      const nextSlice = incomingArr.slice(0, available);
      const nextItems: UploadQueueItem[] = nextSlice.map((file) => {
        seqRef.current += 1;
        const check = validateForTarget(file);
        return {
          localId: makeLocalId(file, seqRef.current),
          file,
          contentType: check.ok ? check.contentType : file.type || "application/octet-stream",
          progress: 0,
          state: check.ok ? "queued" : "failed",
          errorMsg: check.ok ? null : check.error,
        };
      });
      return [...prev, ...nextItems];
    });
  };

  useEffect(() => {
    if (open && initialFiles && initialFiles.length > 0) {
      enqueueFiles(initialFiles);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialFiles]);

  if (!open) {
    return null;
  }

  const updateItem = (localId: string, patch: Partial<UploadQueueItem>): void => {
    setItems((prev) => prev.map((it) => (it.localId === localId ? { ...it, ...patch } : it)));
  };

  const handleCancelItem = (localId: string): void => {
    const ctrl = controllersRef.current.get(localId);
    if (ctrl) {
      ctrl.abort();
      controllersRef.current.delete(localId);
    }
    updateItem(localId, { state: "cancelled", errorMsg: null });
  };

  const handleRemoveItem = (localId: string): void => {
    const ctrl = controllersRef.current.get(localId);
    if (ctrl) {
      ctrl.abort();
      controllersRef.current.delete(localId);
    }
    setItems((prev) => prev.filter((it) => it.localId !== localId));
  };

  const handleStartUpload = async (): Promise<void> => {
    const readyItems = items.filter((it) => it.state === "queued");
    if (readyItems.length === 0 || running) return;

    setRunning(true);
    let completedCount = 0;

    try {
      for (let offset = 0; offset < readyItems.length; offset += INIT_BATCH_SIZE) {
        const batch = readyItems.slice(offset, offset + INIT_BATCH_SIZE);
        for (const it of batch) {
          updateItem(it.localId, { state: "initializing", errorMsg: null });
        }

        let slots;
        try {
          const initRes = await initDocumentsBatchUpload(workspaceId, {
            campaign_id: campaignId || null,
            folder_id: folderId || null,
            files: batch.map((it) => ({
              filename: it.file.name,
              content_type: it.contentType,
              size_bytes: it.file.size,
            })),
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
          slots = initRes.items;
        } catch (err) {
          const msg =
            err instanceof ApiError
              ? translateErrorCode(err.code, err.message)
              : err instanceof Error
                ? err.message
                : t("unknown", { ns: "errors" });
          for (const it of batch) {
            updateItem(it.localId, { state: "failed", errorMsg: msg });
          }
          continue;
        }

        const pairs = batch
          .map((item, idx) => ({ item, slot: slots[idx] }))
          .filter((pair): pair is { item: UploadQueueItem; slot: NonNullable<typeof pair.slot> } =>
            Boolean(pair.slot),
          );

        let cursor = 0;
        const worker = async (): Promise<void> => {
          while (cursor < pairs.length) {
            const currentIdx = cursor;
            cursor += 1;
            const pair = pairs[currentIdx];
            if (!pair) continue;

            const { item, slot } = pair;
            const controller = new AbortController();
            controllersRef.current.set(item.localId, controller);
            updateItem(item.localId, { state: "uploading", progress: 5 });

            try {
              await putFileWithProgress({
                uploadUrl: slot.upload_url,
                headers: slot.headers,
                file: item.file,
                signal: controller.signal,
                onProgress: (pct) => {
                  updateItem(item.localId, { progress: pct });
                },
              });
              updateItem(item.localId, { state: "completing", progress: 100 });
              await completeDocumentVersionUpload(workspaceId, slot.document_id, slot.version_id);
              updateItem(item.localId, { state: "done", progress: 100, errorMsg: null });
              completedCount += 1;
            } catch (err) {
              if (err instanceof DOMException && err.name === "AbortError") {
                updateItem(item.localId, { state: "cancelled", errorMsg: null });
              } else {
                const msg =
                  err instanceof ApiError
                    ? translateErrorCode(err.code, err.message)
                    : err instanceof Error
                      ? err.message
                      : t("unknown", { ns: "errors" });
                updateItem(item.localId, { state: "failed", errorMsg: msg });
              }
            } finally {
              controllersRef.current.delete(item.localId);
            }
          }
        };

        const workers = Array.from({ length: Math.min(MAX_CONCURRENT_PUTS, pairs.length) }, () =>
          worker(),
        );
        await Promise.all(workers);
      }

      if (completedCount > 0) {
        await onUploaded(completedCount);
      }
    } finally {
      setRunning(false);
    }
  };

  const handleRetryFailed = (): void => {
    setItems((prev) =>
      prev.map((it) => {
        if (it.state !== "failed" && it.state !== "cancelled") return it;
        const check = validateForTarget(it.file);
        return {
          ...it,
          state: check.ok ? "queued" : "failed",
          progress: 0,
          errorMsg: check.ok ? null : check.error,
        };
      }),
    );
  };

  const handleClearCompleted = (): void => {
    setItems((prev) => prev.filter((it) => it.state !== "done"));
  };

  const handleDrop = (event: DragEvent<HTMLElement>): void => {
    event.preventDefault();
    setDragActive(false);
    enqueueFiles(event.dataTransfer.files);
  };

  const activeCount = items.filter(
    (i) => i.state === "initializing" || i.state === "uploading" || i.state === "completing",
  ).length;
  const queuedCount = items.filter((i) => i.state === "queued").length;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="doc-upload-modal-title"
        className="flex max-h-[90vh] w-full max-w-2xl flex-col rounded-md border border-light-outline-variant bg-light-surface shadow-xl dark:border-dark-outline-variant dark:bg-dark-surface"
      >
        <div className="flex items-center justify-between border-b border-light-outline-variant px-5 py-4 dark:border-dark-outline-variant">
          <h2
            id="doc-upload-modal-title"
            className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface"
          >
            {t("upload.modalTitle", { ns: "documents" })}
          </h2>
          <button
            type="button"
            disabled={running}
            onClick={onClose}
            aria-label={t("actions.close", { ns: "common" })}
            className="rounded p-1 text-light-on-surface-variant hover:bg-light-surface-container-low disabled:opacity-50"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {/* Target Campaign & Folder Selectors */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="doc-upload-campaign"
                className="mb-1 block font-label text-label-sm text-light-on-surface-variant dark:text-dark-on-surface-variant"
              >
                {t("upload.campaignOptional", { ns: "documents" })}
              </label>
              <select
                id="doc-upload-campaign"
                disabled={running}
                value={campaignId}
                onChange={(e) => setCampaignId(e.target.value)}
                className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
              >
                <option value="">{t("upload.personalNoCampaign", { ns: "documents" })}</option>
                {campaigns.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.title}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="doc-upload-folder"
                className="mb-1 block font-label text-label-sm text-light-on-surface-variant dark:text-dark-on-surface-variant"
              >
                {t("upload.folderTarget", { ns: "documents" })}
              </label>
              <select
                id="doc-upload-folder"
                disabled={running}
                value={folderId}
                onChange={(e) => setFolderId(e.target.value)}
                className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
              >
                <option value="">{t("sidebar.folderParentRoot", { ns: "documents" })}</option>
                {folders.map((f) => (
                  <option key={f.id} value={f.id}>
                    {"— ".repeat(f.depth)}
                    {f.name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {selectedCampaign && (
            <div
              role="status"
              className={`rounded border px-3 py-2 font-body text-body-sm ${
                selectedCampaign.status === "open"
                  ? "border-light-outline-variant bg-light-surface-container-low text-light-on-surface-variant dark:border-dark-outline-variant dark:bg-dark-surface-container-low"
                  : "border-warning bg-warning-container/40 text-on-warning-container"
              }`}
            >
              {selectedCampaign.status === "open"
                ? t("upload.policyHint", {
                    ns: "documents",
                    mimes: selectedCampaign.allowed_mime_types.join(", "),
                    mb: selectedCampaign.max_file_size_mb,
                    files: selectedCampaign.max_files_per_submission,
                  })
                : t("upload.campaignClosedWarning", { ns: "documents" })}
            </div>
          )}

          {queueWarning && (
            <div
              role="alert"
              className="rounded border border-warning bg-warning-container/40 px-3 py-2 font-body text-body-sm text-on-warning-container"
            >
              {queueWarning}
            </div>
          )}

          {/* Drag & Drop Zone matching Stitch S06 */}
          <section
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={handleDrop}
            className={`flex flex-col items-center justify-center gap-3 rounded-md border-2 border-dashed p-6 text-center transition-colors ${
              dragActive
                ? "border-light-primary bg-light-primary-container/50 dark:border-dark-primary dark:bg-dark-primary-container/40"
                : "border-light-primary/60 bg-light-primary-container/20 dark:border-dark-primary/60 dark:bg-dark-primary-container/10"
            }`}
          >
            <div className="flex h-11 w-11 items-center justify-center rounded-full bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary">
              <CloudUpload className="h-6 w-6" aria-hidden="true" />
            </div>
            <div className="space-y-1">
              <p className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
                {t("upload.dropTitle", { ns: "documents" })}
              </p>
              <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("upload.dropSubtitle", { ns: "documents" })}
              </p>
            </div>
            <input
              ref={fileInputRef}
              type="file"
              multiple
              aria-label={t("upload.chooseFiles", { ns: "documents" })}
              onChange={(e) => {
                if (e.target.files) enqueueFiles(e.target.files);
                e.target.value = "";
              }}
              className="sr-only"
            />
            <button
              type="button"
              disabled={running}
              onClick={() => fileInputRef.current?.click()}
              className="rounded border border-light-primary px-4 py-1.5 font-label text-label-md text-light-primary hover:bg-light-primary-container/50 disabled:opacity-50 dark:border-dark-primary dark:text-dark-primary"
            >
              {t("upload.chooseFiles", { ns: "documents" })}
            </button>
          </section>

          {/* AI Usage Transparency Disclosure */}
          <div className="space-y-2">
            {disclosureRequired && (
              <div
                role="note"
                className="rounded border border-indigo-200 bg-indigo-50/70 px-3 py-2 font-body text-body-sm text-indigo-900 dark:border-indigo-900 dark:bg-indigo-950/40 dark:text-indigo-200"
              >
                {t("upload.disclosureRequiredNotice", { ns: "documents" })}
              </div>
            )}
            <AiDisclosureForm
              value={disclosure}
              onChange={setDisclosure}
              disabled={running}
              compact
            />
          </div>

          {/* Queue Items List */}
          {items.length > 0 && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                  {t("upload.queueTitle", { ns: "documents", count: items.length })}
                </h3>
                {activeCount > 0 && (
                  <span className="font-label text-label-sm text-light-primary dark:text-dark-primary">
                    {t("upload.activeCount", {
                      ns: "documents",
                      active: activeCount,
                      total: items.length,
                    })}
                  </span>
                )}
              </div>

              <ul className="space-y-2">
                {items.map((item) => {
                  const isError = item.state === "failed";
                  const isDone = item.state === "done";
                  return (
                    <li
                      key={item.localId}
                      className={`rounded border p-3 ${
                        isError
                          ? "border-error bg-error-container/30"
                          : isDone
                            ? "border-success/50 bg-success-container/30"
                            : "border-light-outline-variant bg-light-surface dark:border-dark-outline-variant dark:bg-dark-surface"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          {isError ? (
                            <FileWarning className="h-4 w-4 shrink-0 text-error" aria-hidden="true" />
                          ) : isDone ? (
                            <CheckCircle2
                              className="h-4 w-4 shrink-0 text-success"
                              aria-hidden="true"
                            />
                          ) : item.state === "uploading" || item.state === "completing" ? (
                            <Loader2
                              className="h-4 w-4 shrink-0 animate-spin text-light-primary dark:text-dark-primary"
                              aria-hidden="true"
                            />
                          ) : (
                            <AlertTriangle
                              className="h-4 w-4 shrink-0 text-light-on-surface-variant"
                              aria-hidden="true"
                            />
                          )}
                          <span className="truncate font-body text-body-sm font-medium">
                            {item.file.name}
                          </span>
                          <span className="shrink-0 font-mono text-mono-sm text-light-on-surface-variant">
                            {formatBytes(item.file.size)}
                          </span>
                        </div>

                        <div className="flex shrink-0 items-center gap-2">
                          <span className="font-label text-label-sm tabular-nums">
                            {item.state === "uploading"
                              ? t("upload.states.uploading", {
                                  ns: "documents",
                                  pct: item.progress,
                                })
                              : t(`upload.states.${item.state}`, { ns: "documents" })}
                          </span>
                          {item.state === "uploading" ? (
                            <button
                              type="button"
                              aria-label={`${t("upload.cancelItem", { ns: "documents" })}: ${item.file.name}`}
                              onClick={() => handleCancelItem(item.localId)}
                              className="rounded p-1 text-error hover:bg-error-container/50"
                            >
                              <X className="h-3.5 w-3.5" aria-hidden="true" />
                            </button>
                          ) : (
                            <button
                              type="button"
                              disabled={running && item.state === "initializing"}
                              aria-label={`${t("actions.delete", { ns: "common" })}: ${item.file.name}`}
                              onClick={() => handleRemoveItem(item.localId)}
                              className="rounded p-1 text-light-on-surface-variant hover:bg-light-surface-container-low disabled:opacity-40"
                            >
                              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                            </button>
                          )}
                        </div>
                      </div>

                      {(item.state === "uploading" || item.state === "completing" || isDone) && (
                        <div
                          role="progressbar"
                          aria-valuenow={item.progress}
                          aria-valuemin={0}
                          aria-valuemax={100}
                          className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-light-surface-container-high dark:bg-dark-surface-container-high"
                        >
                          <div
                            className={`h-full rounded-full ${
                              isDone ? "bg-success" : "bg-light-primary dark:bg-dark-primary"
                            } ${progressWidthClass(item.progress)}`}
                          />
                        </div>
                      )}

                      {item.errorMsg && (
                        <p className="mt-1 font-body text-body-sm text-on-error-container">
                          {item.errorMsg}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-light-outline-variant px-5 py-3 dark:border-dark-outline-variant">
          <div className="flex items-center gap-2">
            {items.some((i) => i.state === "done") && (
              <button
                type="button"
                disabled={running}
                onClick={handleClearCompleted}
                className="rounded border border-light-outline-variant px-3 py-1.5 font-label text-label-sm hover:bg-light-surface-container-low disabled:opacity-50 dark:border-dark-outline-variant"
              >
                {t("upload.clearCompleted", { ns: "documents" })}
              </button>
            )}
            {items.some((i) => i.state === "failed" || i.state === "cancelled") && (
              <button
                type="button"
                disabled={running}
                onClick={handleRetryFailed}
                className="inline-flex items-center gap-1 rounded border border-light-outline-variant px-3 py-1.5 font-label text-label-sm hover:bg-light-surface-container-low disabled:opacity-50 dark:border-dark-outline-variant"
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("upload.retryFailed", { ns: "documents" })}</span>
              </button>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={running}
              onClick={onClose}
              className="rounded border border-light-outline-variant px-3.5 py-1.5 font-label text-label-md hover:bg-light-surface-container-low disabled:opacity-50 dark:border-dark-outline-variant"
            >
              {t("actions.close", { ns: "common" })}
            </button>
            <button
              type="button"
              disabled={running || queuedCount === 0 || disclosureMissing}
              onClick={() => void handleStartUpload()}
              className="rounded bg-light-primary px-4 py-1.5 font-label text-label-md text-light-on-primary disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              {t("upload.startUpload", { ns: "documents" })}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
