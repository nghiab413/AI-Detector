/**
 * Stitch S06 Version History Slide-over Drawer:
 * - Lists v1..vN ordered newest-first, polls automatically while worker finishes validation
 * - Displays SHA-256 (copyable), word_count (PDF/DOCX) or perceptual hashes (JPEG/PNG/WebP)
 * - Short-lived presigned GET download & upload v(N+1) unless finalized (`doc.is_final`)
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, Download, FileUp, Lock, ShieldAlert, Sparkles, X } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { formatBytes, formatDateTime, translateErrorCode } from "../../i18n/vi";
import {
  ApiError,
  completeDocumentVersionUpload,
  getDocumentVersionDownloadUrl,
  initDocumentNewVersion,
  listDocumentVersions,
} from "../../lib/apiClient";
import { assertSafePresignedUrl, putFileWithProgress, validateFileClientSide } from "../../lib/uploadClient";
import type { DocumentOut, DocumentVersionOut } from "../../schemas/api";
import { AiDisclosureForm, type AiDisclosureValue } from "../AiDisclosureForm";
import { useToast } from "../ToastProvider";

interface DocumentVersionsDrawerProps {
  workspaceId: string;
  document: DocumentOut | null;
  canUploadVersion: boolean;
  onClose: () => void;
  onVersionAdded: () => Promise<void> | void;
}

export function DocumentVersionsDrawer({
  workspaceId,
  document,
  canUploadVersion,
  onClose,
  onVersionAdded,
}: DocumentVersionsDrawerProps): ReactNode {
  const { t } = useTranslation(["documents", "common", "errors", "upload"]);
  const { pushToast } = useToast();
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement | null>(null);

  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [copiedSha, setCopiedSha] = useState<string | null>(null);
  const [disclosure, setDisclosure] = useState<AiDisclosureValue>({
    level: "none",
    tools: "",
    note: "",
  });

  const versionsQuery = useQuery({
    queryKey: ["documents", "versions", workspaceId, document?.id],
    queryFn: () => listDocumentVersions(workspaceId, document?.id ?? ""),
    enabled: Boolean(document && workspaceId),
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      const hasInFlight = items.some(
        (v) => v.upload_status === "pending" || v.upload_status === "uploaded",
      );
      return hasInFlight ? 2500 : false;
    },
  });

  if (!document) {
    return null;
  }

  const versions = versionsQuery.data?.items ?? [];
  const nextVersionNo = (versions[0]?.version_no ?? document.current_version?.version_no ?? 1) + 1;

  const handleCopySha = async (sha: string): Promise<void> => {
    try {
      await navigator.clipboard?.writeText(sha);
      setCopiedSha(sha);
      pushToast({ variant: "success", title: t("versions.shaCopied", { ns: "documents" }) });
      setTimeout(() => setCopiedSha((cur) => (cur === sha ? null : cur)), 2000);
    } catch {
      // Clipboard API may be unavailable in restricted contexts.
    }
  };

  const handleDownload = async (version: DocumentVersionOut): Promise<void> => {
    try {
      const res = await getDocumentVersionDownloadUrl(workspaceId, document.id, version.id);
      const safeUrl = assertSafePresignedUrl(res.download_url);
      window.open(safeUrl.toString(), "_blank", "noopener,noreferrer");
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? translateErrorCode(err.code, err.message)
          : err instanceof Error
            ? err.message
            : t("unknown", { ns: "errors" });
      pushToast({ variant: "error", title: msg });
    }
  };

  const handleUploadNewVersion = async (file: File): Promise<void> => {
    setUploadError(null);
    const check = validateFileClientSide(file);
    if (!check.ok) {
      setUploadError(check.error);
      return;
    }

    setUploading(true);
    try {
      const slot = await initDocumentNewVersion(workspaceId, document.id, {
        filename: file.name,
        content_type: check.contentType,
        size_bytes: file.size,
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
      await putFileWithProgress({
        uploadUrl: slot.upload_url,
        headers: slot.headers,
        file,
        onProgress: () => undefined,
      });
      await completeDocumentVersionUpload(workspaceId, document.id, slot.version_id);
      await queryClient.invalidateQueries({
        queryKey: ["documents", "versions", workspaceId, document.id],
      });
      await onVersionAdded();
      pushToast({
        variant: "success",
        title: t("toasts.versionUploaded", { ns: "documents", no: slot.version_no }),
      });
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? translateErrorCode(err.code, err.message)
          : err instanceof Error
            ? err.message
            : t("unknown", { ns: "errors" });
      setUploadError(msg);
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="versions-drawer-title"
        className="flex h-full w-full max-w-lg flex-col border-l border-light-outline-variant bg-light-surface shadow-2xl dark:border-dark-outline-variant dark:bg-dark-surface"
      >
        <div className="flex items-start justify-between gap-3 border-b border-light-outline-variant px-5 py-4 dark:border-dark-outline-variant">
          <div className="min-w-0">
            <h2
              id="versions-drawer-title"
              className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface"
            >
              {t("versions.drawerTitle", { ns: "documents" })}
            </h2>
            <p className="mt-0.5 truncate font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {document.title}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label={t("actions.close", { ns: "common" })}
            className="rounded p-1 text-light-on-surface-variant hover:bg-light-surface-container-low"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {document.is_final ? (
            <div className="flex items-center gap-2 rounded border border-warning/40 bg-warning-container/40 px-3 py-2 font-body text-body-sm text-on-warning-container">
              <Lock className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{t("versions.finalLocked", { ns: "documents" })}</span>
            </div>
          ) : canUploadVersion ? (
            <div className="space-y-3">
              <AiDisclosureForm
                value={disclosure}
                onChange={setDisclosure}
                disabled={uploading}
                compact
              />
              <input
                ref={inputRef}
                type="file"
                className="sr-only"
                aria-label={t("versions.uploadNewVersion", { ns: "documents", next: nextVersionNo })}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) {
                    void handleUploadNewVersion(file);
                  }
                  e.target.value = "";
                }}
              />
              <button
                type="button"
                disabled={uploading}
                onClick={() => inputRef.current?.click()}
                className="inline-flex w-full items-center justify-center gap-2 rounded bg-light-primary px-4 py-2 font-label text-label-md text-light-on-primary disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                <FileUp className="h-4 w-4" aria-hidden="true" />
                <span>
                  {uploading
                    ? t("versions.uploadingVersion", { ns: "documents" })
                    : t("versions.uploadNewVersion", { ns: "documents", next: nextVersionNo })}
                </span>
              </button>
              {uploadError && (
                <div
                  role="alert"
                  className="rounded border border-error/40 bg-error-container/40 px-3 py-2 font-body text-body-sm text-on-error-container"
                >
                  {uploadError}
                </div>
              )}
            </div>
          ) : null}

          {versionsQuery.isLoading ? (
            <p className="font-body text-body-sm text-light-on-surface-variant">
              {t("versions.loading", { ns: "documents" })}
            </p>
          ) : (
            <ol className="space-y-3">
              {versions.map((ver) => {
                const isCurrent = document.current_version_id === ver.id;
                return (
                  <li
                    key={ver.id}
                    className={`rounded-md border p-3.5 ${
                      isCurrent
                        ? "border-light-primary bg-light-primary-container/20 dark:border-dark-primary dark:bg-dark-primary-container/20"
                        : "border-light-outline-variant bg-light-surface dark:border-dark-outline-variant dark:bg-dark-surface"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="rounded bg-light-primary-container px-2 py-0.5 font-mono text-mono-sm text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container">
                          {t("badges.version", { ns: "documents", no: ver.version_no })}
                        </span>
                        {isCurrent && (
                          <span className="rounded-full bg-success-container px-2 py-0.5 font-label text-label-sm text-on-success-container">
                            {t("versions.currentBadge", { ns: "documents" })}
                          </span>
                        )}
                        <span
                          className={`rounded-full px-2 py-0.5 font-label text-label-sm ${
                            ver.upload_status === "validated"
                              ? "bg-success-container text-on-success-container"
                              : ver.upload_status === "failed"
                                ? "bg-error-container text-on-error-container"
                                : "bg-info-container text-on-info-container"
                          }`}
                        >
                          {t(`uploadStatus.${ver.upload_status}`, { ns: "documents" })}
                        </span>
                      </div>

                      {ver.upload_status !== "pending" && (
                        <div className="flex flex-wrap items-center gap-1.5">
                          {ver.upload_status === "validated" && (
                            <Link
                              to={`/documents/${encodeURIComponent(document.id)}/analysis?workspaceId=${encodeURIComponent(workspaceId)}&versionId=${encodeURIComponent(ver.id)}`}
                              onClick={onClose}
                              className="inline-flex items-center gap-1 rounded border border-light-primary/40 bg-light-primary-container/50 px-2.5 py-1 font-label text-label-sm text-light-on-primary-container hover:bg-light-primary-container dark:border-dark-primary/40 dark:bg-dark-primary-container/40 dark:text-dark-on-primary-container"
                            >
                              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>{t("versions.viewAnalysis", { ns: "documents" })}</span>
                            </Link>
                          )}
                          <button
                            type="button"
                            onClick={() => void handleDownload(ver)}
                            className="inline-flex items-center gap-1 rounded border border-light-outline-variant px-2.5 py-1 font-label text-label-sm hover:bg-light-surface-container-low dark:border-dark-outline-variant"
                          >
                            <Download className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>{t("versions.downloadVersion", { ns: "documents" })}</span>
                          </button>
                        </div>
                      )}
                    </div>

                    <p className="mt-2 truncate font-body text-body-sm font-medium">
                      {ver.original_filename}
                    </p>
                    <p className="mt-0.5 font-body text-body-sm text-light-on-surface-variant tabular-nums dark:text-dark-on-surface-variant">
                      {formatBytes(ver.size_bytes)} · {ver.mime_type} ·{" "}
                      {formatDateTime(ver.created_at)}
                    </p>

                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      {ver.ai_disclosure_level && (
                        <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-xs font-semibold text-indigo-900 dark:bg-indigo-950 dark:text-indigo-200">
                          {t(`disclosure.levels.${ver.ai_disclosure_level}.label`, {
                            ns: "upload",
                          })}
                        </span>
                      )}
                      {ver.word_count !== null && (
                        <span className="rounded bg-neutral-container px-2 py-0.5 font-mono text-mono-sm text-on-neutral-container">
                          {t("badges.words", { ns: "documents", count: ver.word_count })}
                        </span>
                      )}
                      {ver.image_phash && (
                        <span className="rounded bg-neutral-container px-2 py-0.5 font-mono text-mono-sm text-on-neutral-container">
                          {t("versions.phashLabel", { ns: "documents" })}: {ver.image_phash}
                        </span>
                      )}
                      {ver.image_dhash && (
                        <span className="rounded bg-neutral-container px-2 py-0.5 font-mono text-mono-sm text-on-neutral-container">
                          {t("versions.dhashLabel", { ns: "documents" })}: {ver.image_dhash}
                        </span>
                      )}
                    </div>

                    {ver.sha256 && (
                      <div className="mt-2 flex items-center justify-between gap-2 rounded bg-light-surface-container-low px-2.5 py-1.5 dark:bg-dark-surface-container-low">
                        <span className="truncate font-mono text-mono-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                          {t("versions.shaLabel", { ns: "documents" })}: {ver.sha256}
                        </span>
                        <button
                          type="button"
                          onClick={() => void handleCopySha(ver.sha256 ?? "")}
                          aria-label={t("versions.copySha", { ns: "documents" })}
                          className="shrink-0 rounded p-1 hover:bg-black/10 dark:hover:bg-white/10"
                        >
                          {copiedSha === ver.sha256 ? (
                            <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" />
                          ) : (
                            <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                        </button>
                      </div>
                    )}

                    {ver.validation_error && (
                      <div className="mt-2 flex items-start gap-1.5 rounded bg-error-container/40 px-2.5 py-1.5 font-body text-body-sm text-on-error-container">
                        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                        <span>
                          {t("versions.validationErrorLabel", { ns: "documents" })}:{" "}
                          {ver.validation_error}
                        </span>
                      </div>
                    )}
                  </li>
                );
              })}
            </ol>
          )}
        </div>
      </div>
    </div>
  );
}
