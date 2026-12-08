/**
 * Stitch S10 Isolated Similarity / Plagiarism Tab:
 * Displays isolated % overlap, threshold flags, run history, filters, citation acceptance & side-by-side preview.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Eye, RefreshCw, ShieldCheck } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  ApiError,
  getSimilaritySourcePreview,
  getVersionSimilarity,
  rerunVersionSimilarity,
  updateCitationDecision,
} from "../../lib/apiClient";
import { useCan } from "../../lib/permissions";
import type { SimilarityMatchOut } from "../../schemas/api";
import { useToast } from "../ToastProvider";
import { SimilaritySideBySideViewer } from "./SimilaritySideBySideViewer";

export interface SimilarityTabProps {
  documentId: string;
  versionId: string;
  workspaceId?: string | null;
}

export function SimilarityTab({
  documentId,
  versionId,
  workspaceId = null,
}: SimilarityTabProps): ReactNode {
  const { t, i18n } = useTranslation("analysis");
  const { can } = useCan();
  const { pushToast } = useToast();
  const queryClient = useQueryClient();

  const [selectedRunNo, setSelectedRunNo] = useState<number | undefined>(undefined);
  const [minPercent, setMinPercent] = useState<number>(0);
  const [sourceFilter, setSourceFilter] = useState<string>("all");
  const [activeMatch, setActiveMatch] = useState<SimilarityMatchOut | null>(null);

  const canRerun = can("similarity:rerun", workspaceId ?? undefined);
  const canDecide = can("review:decide", workspaceId ?? undefined);

  const simQuery = useQuery({
    queryKey: ["documents", "similarity", documentId, versionId, selectedRunNo ?? "latest"],
    queryFn: () => getVersionSimilarity(documentId, versionId, selectedRunNo),
    enabled: Boolean(documentId && versionId),
    retry: (count, err) => !(err instanceof ApiError && err.status === 404) && count < 2,
    refetchInterval: (q) => {
      const st = q.state.data?.status;
      return st === "queued" || st === "running" ? 2500 : false;
    },
  });

  const previewQuery = useQuery({
    queryKey: ["documents", "similarity", "preview", documentId, versionId, activeMatch?.id ?? "none"],
    queryFn: () => getSimilaritySourcePreview(documentId, versionId, activeMatch?.id ?? ""),
    enabled: Boolean(
      activeMatch &&
        !activeMatch.is_masked &&
        activeMatch.matched_source_type !== "cross_workspace" &&
        canDecide,
    ),
  });

  const rerunMut = useMutation({
    mutationFn: () => {
      const lang = i18n.language === "en" ? "en" : "vi";
      return rerunVersionSimilarity(documentId, versionId, lang);
    },
    onSuccess: async (out) => {
      pushToast({
        variant: "success",
        title: t("similarity.rerunToast", { runNo: out.run_no }),
      });
      setSelectedRunNo(out.run_no);
      await queryClient.invalidateQueries({ queryKey: ["documents", "similarity", documentId] });
    },
  });

  const citationMut = useMutation({
    mutationFn: ({ matchId, accepted }: { matchId: string; accepted: boolean }) =>
      updateCitationDecision(documentId, versionId, matchId, { accepted_citation: accepted }),
    onSuccess: async () => {
      pushToast({ variant: "success", title: t("similarity.citationUpdatedToast") });
      await queryClient.invalidateQueries({ queryKey: ["documents", "similarity", documentId] });
      await queryClient.invalidateQueries({ queryKey: ["documents", "compare", documentId] });
    },
  });

  const simData = simQuery.data;
  const filteredMatches = useMemo(() => {
    if (!simData) return [];
    return simData.matches.filter((m) => {
      if (m.similarity_percent < minPercent) return false;
      if (sourceFilter !== "all" && m.matched_source_type !== sourceFilter) return false;
      return true;
    });
  }, [simData, minPercent, sourceFilter]);

  if (simQuery.isLoading) {
    return (
      <div
        role="status"
        className="rounded-2xl border border-slate-200 bg-white p-5 text-sm text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400"
      >
        {t("similarity.loading")}
      </div>
    );
  }

  if (simQuery.isError && simQuery.error instanceof ApiError && simQuery.error.status === 404) {
    return (
      <section
        aria-label={t("similarity.sectionAria")}
        className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900"
      >
        <h2 className="text-base font-semibold text-slate-900 dark:text-white">
          {t("similarity.notReadyTitle")}
        </h2>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          {t("similarity.notReadyBody")}
        </p>
        {canRerun && (
          <button
            type="button"
            disabled={rerunMut.isPending}
            onClick={() => rerunMut.mutate()}
            className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${rerunMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
            <span>{rerunMut.isPending ? t("similarity.rerunning") : t("similarity.rerunBtn")}</span>
          </button>
        )}
      </section>
    );
  }

  if (!simData) return null;

  const exclLabels: string[] = [];
  if (simData.exclude_quotes) exclLabels.push(t("similarity.exclQuotes"));
  if (simData.exclude_references) exclLabels.push(t("similarity.exclRefs"));

  return (
    <section aria-label={t("similarity.sectionAria")} className="space-y-4">
      {/* Isolated warning banner */}
      <div
        role="note"
        className="flex items-start gap-3 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-100"
      >
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700 dark:text-amber-400" aria-hidden="true" />
        <div>
          <p className="font-semibold">{t("similarity.bannerTitle")}</p>
          <p className="mt-0.5 text-xs">{t("similarity.bannerBody")}</p>
        </div>
      </div>

      {/* Summary & KPI Card */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-xs font-medium text-slate-600 dark:text-slate-400">
              {t("similarity.scoreLabel")}
            </p>
            {simData.author_visibility_restricted ? (
              <div className="mt-2 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-300">
                <p className="font-semibold">{t("similarity.authorRestrictedTitle")}</p>
                <p className="mt-0.5">{t("similarity.authorRestrictedBody")}</p>
              </div>
            ) : (
              <div className="mt-1 flex flex-wrap items-baseline gap-3">
                <span className="text-3xl font-bold tabular-nums text-slate-900 dark:text-white">
                  {simData.similarity_score !== null ? `${simData.similarity_score.toFixed(1)}%` : "—"}
                </span>
                {simData.effective_similarity_score !== null &&
                  simData.effective_similarity_score !== undefined &&
                  simData.effective_similarity_score !== simData.similarity_score && (
                    <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200">
                      {t("similarity.effectiveScoreLabel", {
                        score: simData.effective_similarity_score.toFixed(1),
                      })}
                    </span>
                  )}
                {simData.total_word_count > 0 && (
                  <span className="text-xs text-slate-600 dark:text-slate-400">
                    {t("similarity.wordsStat", {
                      matched: simData.matched_word_count,
                      total: simData.total_word_count,
                    })}
                  </span>
                )}
              </div>
            )}

            <div className="mt-3 flex flex-wrap items-center gap-2">
              {simData.campaign_similarity_flag_threshold !== null &&
                simData.campaign_similarity_flag_threshold !== undefined && (
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                    {t("similarity.thresholdBadge", {
                      threshold: simData.campaign_similarity_flag_threshold,
                    })}
                  </span>
                )}
              {simData.flagged_by_similarity && (
                <span className="rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-semibold text-rose-900 dark:bg-rose-950 dark:text-rose-200">
                  {t("similarity.flaggedBadge")}
                </span>
              )}
              {simData.cross_workspace_included && (
                <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 text-xs font-semibold text-indigo-900 dark:bg-indigo-950 dark:text-indigo-200">
                  {t("similarity.crossWorkspaceBadge")}
                </span>
              )}
              {exclLabels.length > 0 && (
                <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  {t("similarity.exclusionsBadge", { items: exclLabels.join(", ") })}
                </span>
              )}
              {simData.self_version_count > 0 && (
                <span className="rounded-full bg-sky-100 px-2.5 py-0.5 text-xs font-medium text-sky-900 dark:bg-sky-950 dark:text-sky-200">
                  {t("similarity.selfVersionNotice", { count: simData.self_version_count })}
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-col items-end gap-2">
            {canRerun && (
              <button
                type="button"
                disabled={
                  rerunMut.isPending ||
                  simData.status === "queued" ||
                  simData.status === "running"
                }
                onClick={() => rerunMut.mutate()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${rerunMut.isPending ? "animate-spin" : ""}`}
                  aria-hidden="true"
                />
                <span>{rerunMut.isPending ? t("similarity.rerunning") : t("similarity.rerunBtn")}</span>
              </button>
            )}
            {simData.runs.length > 1 && (
              <div className="flex flex-wrap gap-1.5" role="group" aria-label={t("detail.runSwitcherAria")}>
                {simData.runs.map((run) => (
                  <button
                    key={run.id}
                    type="button"
                    aria-pressed={run.run_no === simData.run_no}
                    onClick={() => setSelectedRunNo(run.run_no)}
                    className={`rounded-lg border px-2.5 py-1 text-xs font-semibold ${
                      run.run_no === simData.run_no
                        ? "border-indigo-600 bg-indigo-600 text-white"
                        : "border-slate-300 bg-white text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
                    }`}
                  >
                    #{run.run_no}
                    {run.similarity_score !== null ? ` (${run.similarity_score.toFixed(0)}%)` : ""}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Filters & Matched Sources Table */}
      {!simData.author_visibility_restricted && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-end justify-between gap-4 border-b border-slate-200 pb-4 dark:border-slate-800">
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              {t("similarity.matchesTitle", { count: filteredMatches.length })}
            </h2>
            <div className="flex flex-wrap items-center gap-4">
              <label className="flex flex-col gap-1 text-xs font-medium text-slate-700 dark:text-slate-300">
                <span>
                  {t("similarity.filterMinPercent")}: {minPercent}%
                </span>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={5}
                  value={minPercent}
                  onChange={(e) => setMinPercent(Number(e.target.value))}
                  className="w-36 accent-indigo-600"
                />
              </label>

              <label className="flex flex-col gap-1 text-xs font-medium text-slate-700 dark:text-slate-300">
                <span>{t("similarity.filterSourceType")}</span>
                <select
                  value={sourceFilter}
                  onChange={(e) => setSourceFilter(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                >
                  <option value="all">{t("similarity.allSources")}</option>
                  <option value="submission">{t("similarity.sourceTypes.submission")}</option>
                  <option value="reference">{t("similarity.sourceTypes.reference")}</option>
                  <option value="cross_workspace">
                    {t("similarity.sourceTypes.cross_workspace")}
                  </option>
                </select>
              </label>
            </div>
          </div>

          {filteredMatches.length === 0 ? (
            <p className="mt-4 text-sm text-slate-600 dark:text-slate-400">
              {t("similarity.matchesEmpty")}
            </p>
          ) : (
            <ul className="mt-4 space-y-3">
              {filteredMatches.map((match) => (
                <li
                  key={match.id}
                  className={`rounded-xl border p-4 ${
                    match.accepted_citation
                      ? "border-emerald-200 bg-emerald-50/40 dark:border-emerald-900/60 dark:bg-emerald-950/20"
                      : "border-slate-200 bg-slate-50/60 dark:border-slate-800 dark:bg-slate-950/50"
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-1.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-semibold text-slate-900 dark:text-white">
                          {match.display_label}
                        </span>
                        <span className="rounded-full bg-slate-200 px-2 py-0.5 text-xs font-medium text-slate-800 dark:bg-slate-800 dark:text-slate-200">
                          {t(`similarity.sourceTypes.${match.matched_source_type}`)}
                        </span>
                        <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200">
                          {t(`similarity.matchTypes.${match.match_type}`)}
                        </span>
                        {match.is_masked && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-900 dark:bg-amber-950 dark:text-amber-200">
                            <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                            <span>{t("similarity.maskedBadge")}</span>
                          </span>
                        )}
                        {match.accepted_citation && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-semibold text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200">
                            <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                            <span>{t("similarity.acceptedCitationBadge")}</span>
                          </span>
                        )}
                      </div>

                      <div className="flex flex-wrap gap-2 text-xs text-slate-600 dark:text-slate-400">
                        {match.hamming_distance !== null && match.hamming_distance !== undefined && (
                          <span>
                            {t("similarity.hammingBadge", { distance: match.hamming_distance })}
                          </span>
                        )}
                        {match.same_campaign && (
                          <span className="rounded bg-slate-200/70 px-1.5 py-0.5 dark:bg-slate-800">
                            {t("similarity.sameCampaignBadge")}
                          </span>
                        )}
                        {match.shared_tags.length > 0 && (
                          <span>
                            {t("similarity.metadataSharedTags", {
                              tags: match.shared_tags.join(", "),
                            })}
                          </span>
                        )}
                        {match.metadata_overlap.length > 0 && (
                          <span>
                            {t("similarity.metadataOverlap", {
                              fields: match.metadata_overlap.join(", "),
                            })}
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-lg font-bold tabular-nums text-slate-900 dark:text-white">
                        {match.similarity_percent.toFixed(1)}%
                      </span>

                      {match.matched_spans.length > 0 && (
                        <button
                          type="button"
                          onClick={() => setActiveMatch(match)}
                          className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-900 dark:bg-slate-900 dark:text-indigo-300"
                        >
                          <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>{t("similarity.compareSideBySideBtn")}</span>
                        </button>
                      )}

                      {canDecide && (
                        <button
                          type="button"
                          disabled={citationMut.isPending}
                          onClick={() =>
                            citationMut.mutate({
                              matchId: match.id,
                              accepted: !match.accepted_citation,
                            })
                          }
                          className={`rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
                            match.accepted_citation
                              ? "border border-slate-300 bg-white text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
                              : "bg-emerald-600 text-white hover:bg-emerald-700"
                          }`}
                        >
                          {match.accepted_citation
                            ? t("similarity.revokeCitationBtn")
                            : t("similarity.acceptCitationBtn")}
                        </button>
                      )}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {activeMatch && (
        <SimilaritySideBySideViewer
          matchLabel={activeMatch.display_label}
          isMasked={
            activeMatch.is_masked ||
            activeMatch.matched_source_type === "cross_workspace" ||
            !canDecide
          }
          acceptedCitation={activeMatch.accepted_citation}
          sourceText={previewQuery.data?.source_text ?? simData.document_text_preview ?? ""}
          targetText={previewQuery.data?.target_text ?? ""}
          spans={previewQuery.data?.matched_spans ?? activeMatch.matched_spans}
          onClose={() => setActiveMatch(null)}
        />
      )}

      {simData.limitations.length > 0 && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
            {t("similarity.limitationsTitle")}
          </h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-slate-600 dark:text-slate-400">
            {simData.limitations.map((lim, i) => (
              <li key={`lim-${i}`}>{lim}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
