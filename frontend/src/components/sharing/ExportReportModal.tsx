/** Modal for exporting PDF+QR verification reports or formula-safe CSV/XLSX tables. */

import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, FileArchive, FileSpreadsheet, FileText, Loader2, QrCode, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { getActiveLocale } from "../../i18n";
import {
  getExportDownloadUrl,
  getExportStatus,
  requestPdfExport,
  requestTabularExport,
} from "../../lib/sharingApi";
import type { ExportArtifactOut } from "../../schemas/sharing";

interface ExportReportModalProps {
  mode: "pdf" | "tabular";
  documentId?: string;
  documentVersionId?: string | null;
  workspaceId?: string;
  campaignId?: string | null;
  onClose: () => void;
}

export function ExportReportModal({
  mode,
  documentId,
  documentVersionId,
  workspaceId,
  campaignId,
  onClose,
}: ExportReportModalProps): ReactNode {
  const { t } = useTranslation("developer");
  const locale = getActiveLocale();

  const [anonymizeAuthor, setAnonymizeAuthor] = useState(false);
  const [includeSimilarity, setIncludeSimilarity] = useState(true);
  const [activeExport, setActiveExport] = useState<ExportArtifactOut | null>(null);

  const pollQuery = useQuery({
    queryKey: ["export-artifact", activeExport?.id],
    queryFn: () => {
      if (!activeExport) throw new Error("No active export");
      return getExportStatus(activeExport.id);
    },
    enabled: Boolean(
      activeExport && (activeExport.status === "queued" || activeExport.status === "running"),
    ),
    refetchInterval: 1500,
  });

  const currentArtifact = pollQuery.data ?? activeExport;

  const pdfMutation = useMutation({
    mutationFn: () => {
      if (!documentId) throw new Error("Missing documentId");
      return requestPdfExport(documentId, {
        document_version_id: documentVersionId ?? null,
        anonymize_author: anonymizeAuthor,
        include_similarity: includeSimilarity,
        locale,
      });
    },
    onSuccess: (artifact) => setActiveExport(artifact),
  });

  const tabularMutation = useMutation({
    mutationFn: (format: "csv" | "xlsx" | "evidence_zip") => {
      if (!workspaceId) throw new Error("Missing workspaceId");
      return requestTabularExport(workspaceId, {
        format,
        campaign_id: campaignId ?? null,
        locale,
      });
    },
    onSuccess: (artifact) => setActiveExport(artifact),
  });

  const downloadMutation = useMutation({
    mutationFn: (exportId: string) => getExportDownloadUrl(exportId),
    onSuccess: (res) => {
      window.open(res.download_url, "_blank", "noopener,noreferrer");
    },
  });

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="export-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
    >
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 dark:bg-indigo-950/50 dark:text-indigo-400">
              {mode === "pdf" ? (
                <FileText className="h-5 w-5" aria-hidden="true" />
              ) : (
                <FileSpreadsheet className="h-5 w-5" aria-hidden="true" />
              )}
            </div>
            <div>
              <h2
                id="export-modal-title"
                className="text-lg font-semibold text-slate-900 dark:text-white"
              >
                {t("exportModal.title")}
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {mode === "pdf" ? t("exportModal.pdfDesc") : t("exportModal.tabularDesc")}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label={t("exportModal.close")}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        <div className="mt-5 space-y-4">
          {mode === "pdf" ? (
            <>
              <div className="space-y-2">
                <label className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={anonymizeAuthor}
                    onChange={(e) => setAnonymizeAuthor(e.target.checked)}
                    className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                  />
                  {t("exportModal.anonymizeLabel")}
                </label>
                <label className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={includeSimilarity}
                    onChange={(e) => setIncludeSimilarity(e.target.checked)}
                    className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                  />
                  {t("exportModal.includeSimilarityLabel")}
                </label>
              </div>
              <button
                type="button"
                disabled={pdfMutation.isPending}
                onClick={() => pdfMutation.mutate()}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
              >
                <QrCode className="h-4 w-4" aria-hidden="true" />
                {t("exportModal.exportPdfButton")}
              </button>
            </>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <button
                type="button"
                disabled={tabularMutation.isPending}
                onClick={() => tabularMutation.mutate("csv")}
                className="inline-flex items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-60 dark:bg-blue-600 dark:hover:bg-blue-700"
              >
                <FileSpreadsheet className="h-4 w-4" aria-hidden="true" />
                {t("exportModal.csvButton")}
              </button>
              <button
                type="button"
                disabled={tabularMutation.isPending}
                onClick={() => tabularMutation.mutate("xlsx")}
                className="inline-flex items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:hover:bg-slate-800"
              >
                <FileSpreadsheet className="h-4 w-4" aria-hidden="true" />
                {t("exportModal.xlsxButton")}
              </button>
              <button
                type="button"
                disabled={tabularMutation.isPending}
                onClick={() => tabularMutation.mutate("evidence_zip")}
                className="inline-flex items-center justify-center gap-2 rounded-xl border border-indigo-300 bg-indigo-50 px-4 py-2.5 text-sm font-semibold text-indigo-900 hover:bg-indigo-100 disabled:opacity-60 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-200 dark:hover:bg-indigo-950"
              >
                <FileArchive className="h-4 w-4" aria-hidden="true" />
                {t("exportModal.evidenceZipButton")}
              </button>
            </div>
          )}

          {currentArtifact && (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/60">
              {(currentArtifact.status === "queued" || currentArtifact.status === "running") && (
                <div className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
                  <Loader2 className="h-4 w-4 animate-spin text-indigo-600" aria-hidden="true" />
                  <span>{t("exportModal.processing")}</span>
                </div>
              )}

              {currentArtifact.status === "failed" && (
                <p className="text-sm font-medium text-rose-600 dark:text-rose-400">
                  {t("exportModal.failed")}
                </p>
              )}

              {currentArtifact.status === "completed" && (
                <div className="space-y-3">
                  <p className="text-sm font-semibold text-emerald-700 dark:text-emerald-400">
                    {t("exportModal.ready")}
                  </p>
                  {currentArtifact.verify_url && (
                    <div className="text-xs text-slate-600 dark:text-slate-400">
                      <span className="font-medium">{t("exportModal.verifyLinkLabel")}: </span>
                      <a
                        href={currentArtifact.verify_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-indigo-600 underline dark:text-indigo-400"
                      >
                        {currentArtifact.verify_url}
                      </a>
                    </div>
                  )}
                  <button
                    type="button"
                    disabled={downloadMutation.isPending}
                    onClick={() => downloadMutation.mutate(currentArtifact.id)}
                    className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
                  >
                    <Download className="h-4 w-4" aria-hidden="true" />
                    {t("exportModal.downloadButton")}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
