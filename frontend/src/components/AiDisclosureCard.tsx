/**
 * Side-by-side AI Disclosure vs Automated Detection Comparison Card on AnalysisDetailPage.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Edit3, HelpCircle, ShieldCheck, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { formatDateTime } from "../i18n/vi";
import { ApiError, updateDocumentVersionDisclosure, updateFileDisclosure } from "../lib/apiClient";
import type { AiDisclosureComparison, DisclosureAlignmentStatus } from "../schemas/api";
import { AiDisclosureForm, type AiDisclosureValue } from "./AiDisclosureForm";

function alignmentBadgeStyle(status: DisclosureAlignmentStatus): string {
  switch (status) {
    case "consistent":
      return "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-200";
    case "mismatch_high":
      return "border-rose-200 bg-rose-50 text-rose-900 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200";
    case "mismatch_moderate":
      return "border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-200";
    case "low_confidence":
    case "pending_analysis":
    case "not_disclosed":
      return "border-slate-200 bg-slate-100 text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200";
  }
}

interface AiDisclosureCardProps {
  analysisId: string;
  fileId?: string | null;
  workspaceId?: string | null;
  documentId?: string | null;
  documentVersionId?: string | null;
  disclosure: AiDisclosureComparison | null | undefined;
  aiProbability: number | null;
  confidence: number | null;
}

export function AiDisclosureCard({
  analysisId,
  fileId,
  workspaceId,
  documentId,
  documentVersionId,
  disclosure,
  aiProbability,
  confidence,
}: AiDisclosureCardProps): ReactNode {
  const { t } = useTranslation("analysis");
  const { t: tu } = useTranslation("upload");
  const queryClient = useQueryClient();

  const [editing, setEditing] = useState(false);
  const [formValue, setFormValue] = useState<AiDisclosureValue>({
    level: disclosure?.level ?? "none",
    tools: disclosure?.tools ?? "",
    note: disclosure?.note ?? "",
  });
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const canEdit = Boolean(fileId || (workspaceId && documentId && documentVersionId));

  const mutation = useMutation({
    mutationFn: async () => {
      if (!formValue.level) {
        throw new Error(t("disclosure.selectLevelRequired"));
      }
      const payload = {
        ai_disclosure_level: formValue.level,
        ai_disclosure_tools: formValue.tools.trim() || null,
        ai_disclosure_note: formValue.note.trim() || null,
      };
      if (workspaceId && documentId && documentVersionId) {
        return updateDocumentVersionDisclosure(workspaceId, documentId, documentVersionId, payload);
      }
      if (fileId) {
        return updateFileDisclosure(fileId, payload);
      }
      throw new Error(t("disclosure.saveError"));
    },
    onSuccess: () => {
      setEditing(false);
      setErrorMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["analysis", analysisId] });
      if (fileId) {
        void queryClient.invalidateQueries({ queryKey: ["file", fileId] });
      }
      if (documentId) {
        void queryClient.invalidateQueries({ queryKey: ["version-analyses"] });
      }
      void queryClient.invalidateQueries({ queryKey: ["analyses"] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof ApiError ? err.message : t("disclosure.saveError"));
    },
  });

  const alignment: DisclosureAlignmentStatus = disclosure?.alignment_status ?? "not_disclosed";
  const isMismatch = alignment === "mismatch_high" || alignment === "mismatch_moderate";

  function openEditor(): void {
    setFormValue({
      level: disclosure?.level ?? "none",
      tools: disclosure?.tools ?? "",
      note: disclosure?.note ?? "",
    });
    setErrorMsg(null);
    setEditing(true);
  }

  return (
    <section
      aria-label={t("disclosure.sectionAria")}
      className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
          <div>
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              {t("disclosure.title")}
            </h2>
            <p className="text-xs text-slate-600 dark:text-slate-400">
              {t("disclosure.subtitle")}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${alignmentBadgeStyle(alignment)}`}
          >
            {alignment === "consistent" ? (
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            ) : isMismatch ? (
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <HelpCircle className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>{t(`disclosure.alignment.${alignment}.label`)}</span>
          </span>

          {!editing && canEdit && (
            <button
              type="button"
              onClick={openEditor}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>
                {disclosure?.level ? t("disclosure.editButton") : t("disclosure.declareButton")}
              </span>
            </button>
          )}
        </div>
      </div>

      {editing ? (
        <div className="mt-4 space-y-3">
          {errorMsg && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
            >
              {errorMsg}
            </div>
          )}
          <AiDisclosureForm
            value={formValue}
            onChange={setFormValue}
            disabled={mutation.isPending}
            compact
          />
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              disabled={mutation.isPending}
              onClick={() => setEditing(false)}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("disclosure.cancelButton")}</span>
            </button>
            <button
              type="button"
              disabled={mutation.isPending || !formValue.level}
              onClick={() => mutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
            >
              {mutation.isPending ? t("disclosure.saving") : t("disclosure.saveButton")}
            </button>
          </div>
        </div>
      ) : (
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/60">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              {t("disclosure.authorDeclarationHeading")}
            </p>
            {disclosure?.level ? (
              <div className="mt-2 space-y-1.5">
                <p className="text-sm font-semibold text-slate-900 dark:text-white">
                  {tu(`disclosure.levels.${disclosure.level}.label`)}
                </p>
                {disclosure.tools && (
                  <p className="text-xs text-slate-700 dark:text-slate-300">
                    <span className="font-semibold">{t("disclosure.toolsPrefix")}</span>{" "}
                    {disclosure.tools}
                  </p>
                )}
                {disclosure.note && (
                  <p className="text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                    <span className="font-semibold">{t("disclosure.notePrefix")}</span>{" "}
                    {disclosure.note}
                  </p>
                )}
                {disclosure.disclosed_at && (
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    {t("disclosure.disclosedAt", {
                      time: formatDateTime(disclosure.disclosed_at),
                    })}
                  </p>
                )}
              </div>
            ) : (
              <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">
                {t("disclosure.emptyNotice")}
              </p>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/60">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
              {t("disclosure.systemEstimateHeading")}
            </p>
            <div className="mt-2 flex items-baseline gap-3">
              <span className="text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                {aiProbability !== null ? `${aiProbability.toFixed(1)}%` : "—"}
              </span>
              {confidence !== null && (
                <span className="text-xs text-slate-600 dark:text-slate-400">
                  {t("disclosure.confidenceInline", { value: confidence.toFixed(1) })}
                </span>
              )}
            </div>
            <p className="mt-2 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
              {t(`disclosure.alignment.${alignment}.desc`)}
            </p>
          </div>
        </div>
      )}
    </section>
  );
}
