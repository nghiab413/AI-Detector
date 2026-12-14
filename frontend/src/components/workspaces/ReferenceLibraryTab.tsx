/**
 * Workspace Reference Library Management Panel (Reviewer / Owner / Admin only).
 * Supports presigned upload -> RustFS -> worker winnowing/image index, search & deletion.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpenCheck, Search, Trash2, Upload } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  ApiError,
  completeReferenceUpload,
  deleteWorkspaceReference,
  initReferenceUpload,
  listWorkspaceReferences,
} from "../../lib/apiClient";
import { useCan } from "../../lib/permissions";
import { putFileWithProgress } from "../../lib/uploadClient";
import type { ReferenceDocumentOut } from "../../schemas/api";
import { useToast } from "../ToastProvider";

export interface ReferenceLibraryTabProps {
  workspaceId: string;
}

export function ReferenceLibraryTab({ workspaceId }: ReferenceLibraryTabProps): ReactNode {
  const { t } = useTranslation(["workspace", "errors"]);
  const { can } = useCan();
  const { pushToast } = useToast();
  const queryClient = useQueryClient();

  const canManage = can("reference:manage", workspaceId);
  const [searchQuery, setSearchQuery] = useState("");
  const [title, setTitle] = useState("");
  const [sourceLabel, setSourceLabel] = useState("");
  const [isTemplateExclusion, setIsTemplateExclusion] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<ReferenceDocumentOut | null>(null);

  const refsQuery = useQuery({
    queryKey: ["workspaces", workspaceId, "references", searchQuery.trim()],
    queryFn: () =>
      listWorkspaceReferences(workspaceId, {
        q: searchQuery.trim() || undefined,
        limit: 50,
      }),
    enabled: Boolean(workspaceId),
    refetchInterval: (q) =>
      (q.state.data?.items ?? []).some((item) => item.status === "pending") ? 2500 : false,
  });

  const deleteMut = useMutation({
    mutationFn: (refId: string) => deleteWorkspaceReference(workspaceId, refId),
    onSuccess: async () => {
      setPendingDelete(null);
      pushToast({
        variant: "success",
        title: t("detail.references.deletedToast", { ns: "workspace" }),
      });
      await queryClient.invalidateQueries({ queryKey: ["workspaces", workspaceId, "references"] });
    },
    onError: (err: unknown) => {
      setFormError(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
      setPendingDelete(null);
    },
  });

  const handleUpload = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    setFormError(null);
    if (!selectedFile || title.trim().length < 2) return;
    setUploading(true);
    try {
      const init = await initReferenceUpload(workspaceId, {
        title: title.trim(),
        source_label: sourceLabel.trim() || null,
        is_template_exclusion: isTemplateExclusion,
        original_filename: selectedFile.name,
        mime_type: selectedFile.type || "application/pdf",
        size_bytes: Math.max(1, selectedFile.size),
      });
      await putFileWithProgress({
        uploadUrl: init.upload_url,
        headers: init.headers,
        file: selectedFile,
        onProgress: () => undefined,
      });
      await completeReferenceUpload(workspaceId, init.reference_id);
      setTitle("");
      setSourceLabel("");
      setIsTemplateExclusion(false);
      setSelectedFile(null);
      pushToast({
        variant: "success",
        title: t("detail.references.uploadedToast", { ns: "workspace" }),
      });
      await queryClient.invalidateQueries({ queryKey: ["workspaces", workspaceId, "references"] });
    } catch (err: unknown) {
      setFormError(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    } finally {
      setUploading(false);
    }
  };

  const items = refsQuery.data?.items ?? [];

  return (
    <section
      aria-label={t("detail.references.sectionAria", { ns: "workspace" })}
      className="space-y-6"
    >
      <div className="rounded-md border border-light-outline-variant bg-light-surface p-5 dark:border-dark-outline-variant dark:bg-dark-surface">
        <div className="flex items-start gap-3">
          <BookOpenCheck className="mt-0.5 h-5 w-5 text-light-primary dark:text-dark-primary" aria-hidden="true" />
          <div>
            <h2 className="font-headline text-headline-sm text-light-on-surface dark:text-dark-on-surface">
              {t("detail.references.title", { ns: "workspace" })}
            </h2>
            <p className="mt-1 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("detail.references.subtitle", { ns: "workspace" })}
            </p>
          </div>
        </div>

        {canManage && (
          <form onSubmit={handleUpload} className="mt-5 grid gap-3 border-t border-light-outline-variant pt-4 sm:grid-cols-2 dark:border-dark-outline-variant">
            <div>
              <label
                htmlFor="ref-title"
                className="mb-1 block font-label text-label-sm"
              >
                {t("detail.references.titleLabel", { ns: "workspace" })}
              </label>
              <input
                id="ref-title"
                type="text"
                required
                minLength={2}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder={t("detail.references.titlePlaceholder", { ns: "workspace" })}
                className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2 text-sm dark:border-dark-outline-variant dark:bg-dark-surface"
              />
            </div>

            <div>
              <label
                htmlFor="ref-source"
                className="mb-1 block font-label text-label-sm"
              >
                {t("detail.references.sourceLabel", { ns: "workspace" })}
              </label>
              <input
                id="ref-source"
                type="text"
                value={sourceLabel}
                onChange={(e) => setSourceLabel(e.target.value)}
                placeholder={t("detail.references.sourcePlaceholder", { ns: "workspace" })}
                className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2 text-sm dark:border-dark-outline-variant dark:bg-dark-surface"
              />
            </div>

            <label className="sm:col-span-2 flex cursor-pointer items-center gap-2.5 rounded border border-light-outline-variant bg-light-surface-container-low/60 px-3 py-2 text-xs text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface-container-low/60 dark:text-dark-on-surface">
              <input
                type="checkbox"
                checked={isTemplateExclusion}
                onChange={(e) => setIsTemplateExclusion(e.target.checked)}
                className="h-4 w-4 accent-light-primary"
              />
              <span>{t("detail.references.templateExclusionLabel", { ns: "workspace" })}</span>
            </label>

            <div className="sm:col-span-2 flex flex-wrap items-end justify-between gap-3">
              <div className="flex-1 min-w-60">
                <label
                  htmlFor="ref-file"
                  className="mb-1 block font-label text-label-sm"
                >
                  {t("detail.references.fileLabel", { ns: "workspace" })}
                </label>
                <input
                  id="ref-file"
                  type="file"
                  accept=".pdf,.docx,.jpg,.jpeg,.png,.webp"
                  onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
                  className="block w-full text-xs text-slate-700 dark:text-slate-300"
                />
              </div>
              <button
                type="submit"
                disabled={uploading || !selectedFile || title.trim().length < 2}
                className="inline-flex items-center gap-1.5 rounded bg-light-primary px-4 py-2 font-label text-label-md text-light-on-primary hover:opacity-90 disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                <Upload className="h-4 w-4" aria-hidden="true" />
                <span>
                  {uploading
                    ? t("detail.references.uploading", { ns: "workspace" })
                    : t("detail.references.uploadBtn", { ns: "workspace" })}
                </span>
              </button>
            </div>
          </form>
        )}

        {formError && (
          <p role="alert" className="mt-3 rounded bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:bg-rose-950/60 dark:text-rose-200">
            {formError}
          </p>
        )}
      </div>

      <div className="rounded-md border border-light-outline-variant bg-light-surface p-5 dark:border-dark-outline-variant dark:bg-dark-surface">
        <div className="relative mb-4 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" aria-hidden="true" />
          <input
            type="search"
            aria-label={t("detail.references.searchPlaceholder", { ns: "workspace" })}
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder={t("detail.references.searchPlaceholder", { ns: "workspace" })}
            className="w-full rounded border border-light-outline-variant bg-light-surface py-2 pl-9 pr-3 text-sm dark:border-dark-outline-variant dark:bg-dark-surface"
          />
        </div>

        {refsQuery.isLoading ? (
          <div role="status" className="h-24 animate-pulse rounded bg-light-surface-container-low" />
        ) : items.length === 0 ? (
          <p className="py-6 text-center text-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("detail.references.empty", { ns: "workspace" })}
          </p>
        ) : (
          <ul className="divide-y divide-light-outline-variant dark:divide-dark-outline-variant">
            {items.map((ref) => (
              <li key={ref.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-label text-label-lg text-light-on-surface dark:text-dark-on-surface">
                      {ref.title}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-xs font-semibold ${
                        ref.status === "indexed"
                          ? "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200"
                          : ref.status === "failed"
                            ? "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200"
                            : "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200"
                      }`}
                    >
                      {t(`detail.references.status.${ref.status}`, { ns: "workspace" })}
                    </span>
                    {ref.is_template_exclusion && (
                      <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-xs font-semibold text-indigo-900 dark:bg-indigo-950 dark:text-indigo-200">
                        {t("detail.references.templateExclusionBadge", { ns: "workspace" })}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-light-on-surface-variant dark:text-dark-on-surface-variant">
                    {ref.original_filename}
                    {ref.source_label ? ` · ${ref.source_label}` : ""}
                    {ref.word_count !== null && ref.word_count !== undefined
                      ? ` · ${t("detail.references.wordsBadge", { ns: "workspace", count: ref.word_count })}`
                      : ""}
                  </p>
                </div>

                {canManage && (
                  <button
                    type="button"
                    onClick={() => setPendingDelete(ref)}
                    className="inline-flex items-center gap-1 rounded border border-rose-200 px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-900 dark:text-rose-300"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{t("detail.references.deleteBtn", { ns: "workspace" })}</span>
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      {pendingDelete && (
        <div
          role="alertdialog"
          aria-modal="true"
          aria-labelledby="ref-del-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
        >
          <div className="w-full max-w-md space-y-4 rounded-xl bg-white p-6 shadow-xl dark:bg-slate-900">
            <h3 id="ref-del-title" className="text-base font-bold text-slate-900 dark:text-white">
              {t("detail.references.confirmDeleteTitle", {
                ns: "workspace",
                title: pendingDelete.title,
              })}
            </h3>
            <p className="text-sm text-slate-600 dark:text-slate-300">
              {t("detail.references.confirmDeleteDesc", { ns: "workspace" })}
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPendingDelete(null)}
                className="rounded-lg border border-slate-300 px-3.5 py-2 text-xs font-semibold text-slate-700 dark:border-slate-700 dark:text-slate-200"
              >
                {t("detail.references.confirmCancel", { ns: "workspace" })}
              </button>
              <button
                type="button"
                disabled={deleteMut.isPending}
                onClick={() => deleteMut.mutate(pendingDelete.id)}
                className="rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
              >
                {t("detail.references.confirmDeleteSubmit", { ns: "workspace" })}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
