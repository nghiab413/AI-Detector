/**
 * Stitch S08 & S09 Analysis Detail Page:
 * Supports `/analyses/:analysisId` and `/documents/:docId/analysis?workspaceId=&versionId=`.
 * Features AI probability gauge, ELA side-by-side & zoom, structured EXIF/XMP tree (role-redacted),
 * suspicious text spans, Revision Advisor, v1<->v2 Version Compare, Run History & Re-run trigger.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  CheckSquare,
  FileDown,
  Info,
  RefreshCw,
  Share2,
  Square,
  Trash2,
} from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { AiDisclosureCard } from "../components/AiDisclosureCard";
import { ChatPanel } from "../components/ChatPanel";
import { DocumentSpansViewer } from "../components/DocumentSpansViewer";
import { FalsePositiveGuardCard } from "../components/FalsePositiveGuardCard";
import { ImageHeatmapViewer } from "../components/ImageHeatmapViewer";
import { ProbabilityGauge } from "../components/ProbabilityGauge";
import { SignalList } from "../components/SignalList";
import { useToast } from "../components/ToastProvider";
import { ExifXmpTreeViewer } from "../components/analysis/ExifXmpTreeViewer";
import { RevisionAdvisorTab } from "../components/analysis/RevisionAdvisorTab";
import { SimilarityTab } from "../components/analysis/SimilarityTab";
import { VersionCompareTab } from "../components/analysis/VersionCompareTab";
import { ReviewWorkspacePanel } from "../components/review/ReviewWorkspacePanel";
import { ExportReportModal } from "../components/sharing/ExportReportModal";
import { ShareLinkModal } from "../components/sharing/ShareLinkModal";
import {
  formatAnalysisStatus,
  formatCategory,
  formatDateTime,
  formatPriority,
  getDisclaimerFallback,
  translateErrorCode,
} from "../i18n/vi";
import {
  ApiError,
  deleteAnalysis,
  deleteFile,
  getAnalysis,
  getDocumentVersionDownloadUrl,
  getFile,
  getFileDownloadUrl,
  getWorkspaceDocument,
  listVersionAnalyses,
  rerunAnalysisById,
  rerunVersionAnalysis,
} from "../lib/apiClient";
import { useCan } from "../lib/permissions";
import { listDocumentNotes } from "../lib/reviewApi";
import type { AnalysisResult } from "../schemas/api";
import type { ImageBboxAnchor, ReviewNoteOut, TextOffsetAnchor } from "../schemas/review";

type AnalysisTab =
  | "overview"
  | "exif"
  | "spans"
  | "advisor"
  | "compare"
  | "similarity"
  | "review";

function priorityBadgeClass(priority: "high" | "medium" | "low"): string {
  if (priority === "high") {
    return "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200";
  }
  if (priority === "medium") {
    return "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200";
  }
  return "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
}

function isInFlight(item: AnalysisResult | undefined | null): boolean {
  return item?.status === "queued" || item?.status === "running";
}

export function AnalysisDetailPage(): ReactNode {
  const { t, i18n } = useTranslation("analysis");
  const { analysisId = "", docId = "" } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { can } = useCan();
  const { pushToast } = useToast();

  const workspaceIdParam = searchParams.get("workspaceId") ?? searchParams.get("workspace_id") ?? "";
  const versionIdParam = searchParams.get("versionId") ?? searchParams.get("version_id") ?? "";
  const rawTab = searchParams.get("tab");
  const activeTab: AnalysisTab =
    rawTab === "exif" ||
    rawTab === "spans" ||
    rawTab === "advisor" ||
    rawTab === "compare" ||
    rawTab === "similarity" ||
    rawTab === "review"
      ? rawTab
      : "overview";

  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [checkedSteps, setCheckedSteps] = useState<Record<number, boolean>>({});
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [pendingTextAnchor, setPendingTextAnchor] = useState<TextOffsetAnchor | null>(null);
  const [pendingImageAnchor, setPendingImageAnchor] = useState<ImageBboxAnchor | null>(null);
  const [selectedNoteId, setSelectedNoteId] = useState<string | null>(null);
  const [shareOpen, setShareOpen] = useState(false);
  const [exportPdfOpen, setExportPdfOpen] = useState(false);

  const singleAnalysisQuery = useQuery({
    queryKey: ["analysis", analysisId],
    queryFn: () => getAnalysis(analysisId),
    enabled: Boolean(analysisId),
    refetchInterval: (q) => (isInFlight(q.state.data) ? 1500 : false),
  });

  const docQuery = useQuery({
    queryKey: ["workspace-document", workspaceIdParam, docId],
    queryFn: () => getWorkspaceDocument(workspaceIdParam, docId),
    enabled: Boolean(!analysisId && docId && workspaceIdParam && !versionIdParam),
  });

  const resolvedDocId = docId || singleAnalysisQuery.data?.document_id || "";
  const resolvedVersionId =
    versionIdParam ||
    singleAnalysisQuery.data?.document_version_id ||
    docQuery.data?.current_version_id ||
    "";

  const versionHistoryQuery = useQuery({
    queryKey: ["version-analyses", resolvedDocId, resolvedVersionId],
    queryFn: () => listVersionAnalyses(resolvedDocId, resolvedVersionId),
    enabled: Boolean(resolvedDocId && resolvedVersionId),
    refetchInterval: (q) => {
      const first = q.state.data?.items?.[0];
      return isInFlight(first) ? 1500 : false;
    },
  });

  const analysis = useMemo(() => {
    const runs = versionHistoryQuery.data?.items ?? [];
    if (selectedRunId) {
      const picked = runs.find((r) => r.id === selectedRunId);
      if (picked) {
        return picked;
      }
    }
    if (analysisId && singleAnalysisQuery.data) {
      const matchingRun = runs.find((r) => r.id === analysisId);
      return matchingRun ?? singleAnalysisQuery.data;
    }
    return runs[0] ?? undefined;
  }, [analysisId, singleAnalysisQuery.data, versionHistoryQuery.data?.items, selectedRunId]);

  const activeAnalysisId = analysis?.id ?? analysisId;
  const fileId = analysis?.file_id ?? null;
  const isDone = analysis?.status === "done";

  const fileQuery = useQuery({
    queryKey: ["file", fileId],
    queryFn: () => getFile(fileId ?? ""),
    enabled: Boolean(fileId),
  });

  const isImage =
    fileQuery.data?.file_category === "image" || analysis?.media_kind === "image";

  const fileDownloadUrlQuery = useQuery({
    queryKey: ["file-download-url", fileId],
    queryFn: () => getFileDownloadUrl(fileId ?? ""),
    enabled: Boolean(fileId && isDone && isImage),
    staleTime: 60_000,
  });

  const docDownloadUrlQuery = useQuery({
    queryKey: [
      "doc-version-download-url",
      analysis?.workspace_id,
      analysis?.document_id,
      analysis?.document_version_id,
    ],
    queryFn: () =>
      getDocumentVersionDownloadUrl(
        analysis?.workspace_id ?? "",
        analysis?.document_id ?? "",
        analysis?.document_version_id ?? "",
      ),
    enabled: Boolean(
      !fileId &&
        isDone &&
        isImage &&
        analysis?.workspace_id &&
        analysis?.document_id &&
        analysis?.document_version_id,
    ),
    staleTime: 60_000,
  });

  const originalImageUrl =
    fileDownloadUrlQuery.data?.download_url ?? docDownloadUrlQuery.data?.download_url ?? null;

  const canRerun = Boolean(
    (analysis?.document_version_id || resolvedVersionId) &&
      can("analysis:rerun", analysis?.workspace_id ?? (workspaceIdParam || null)),
  );

  const rerunMut = useMutation({
    mutationFn: () => {
      const lang = i18n.language === "en" ? "en" : "vi";
      if (resolvedDocId && resolvedVersionId) {
        return rerunVersionAnalysis(resolvedDocId, resolvedVersionId, lang);
      }
      return rerunAnalysisById(activeAnalysisId, lang);
    },
    onSuccess: (res) => {
      pushToast({
        variant: "success",
        title: t("detail.rerunSuccess", { runNo: res.run_no }),
      });
      setSelectedRunId(res.analysis_id);
      void queryClient.invalidateQueries({ queryKey: ["version-analyses"] });
      void queryClient.invalidateQueries({ queryKey: ["analysis"] });
      if (analysisId && res.analysis_id !== analysisId) {
        navigate(`/analyses/${encodeURIComponent(res.analysis_id)}`, { replace: true });
      }
    },
    onError: (err: unknown) => {
      const msg =
        err instanceof ApiError
          ? translateErrorCode(err.code, err.message)
          : t("detail.rerunError");
      pushToast({ variant: "error", title: msg });
    },
  });

  const deleteAnalysisMut = useMutation({
    mutationFn: () => deleteAnalysis(activeAnalysisId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["analyses"] });
      navigate("/dashboard", { replace: true });
    },
    onError: (err: unknown) => {
      setDeleteError(err instanceof ApiError ? err.message : t("detail.deleteAnalysisError"));
    },
  });

  const deleteFileMut = useMutation({
    mutationFn: () => deleteFile(fileId ?? ""),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["analyses"] });
      navigate("/dashboard", { replace: true });
    },
    onError: (err: unknown) => {
      setDeleteError(err instanceof ApiError ? err.message : t("detail.deleteFileError"));
    },
  });

  const docNotesQuery = useQuery({
    queryKey: ["document-notes", resolvedDocId],
    queryFn: () => listDocumentNotes(resolvedDocId),
    enabled: Boolean(resolvedDocId),
  });

  const isLoadingMain =
    (analysisId ? singleAnalysisQuery.isLoading : docQuery.isLoading || versionHistoryQuery.isLoading) &&
    !analysis;

  if (isLoadingMain) {
    return (
      <div className="space-y-4" role="status" aria-label={t("detail.loadingAria")}>
        <div className="h-10 w-64 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800" />
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="h-52 animate-pulse rounded-2xl bg-slate-200 dark:bg-slate-800" />
          <div className="h-52 animate-pulse rounded-2xl bg-slate-200 dark:bg-slate-800" />
        </div>
      </div>
    );
  }

  const queryError = singleAnalysisQuery.error ?? versionHistoryQuery.error ?? docQuery.error;
  if (queryError || !analysis) {
    if (!queryError && resolvedDocId && workspaceIdParam && activeTab === "review") {
      return (
        <div className="space-y-6">
          <div className="flex items-center justify-between gap-3">
            <Link
              to={`/review-queue?workspaceId=${encodeURIComponent(workspaceIdParam)}`}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-700 hover:underline dark:text-indigo-400"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("detail.backToList")}</span>
            </Link>
          </div>
          <ReviewWorkspacePanel
            documentId={resolvedDocId}
            workspaceId={workspaceIdParam}
            versionId={resolvedVersionId || null}
            mediaKind={docQuery.data?.current_version?.media_kind ?? null}
            pendingTextAnchor={pendingTextAnchor}
            pendingImageAnchor={pendingImageAnchor}
            selectedNoteId={selectedNoteId}
            onClearPendingAnchor={() => {
              setPendingTextAnchor(null);
              setPendingImageAnchor(null);
            }}
          />
        </div>
      );
    }
    const errMsg =
      queryError instanceof ApiError ? queryError.message : t("detail.notFoundFallback");
    return (
      <div className="mx-auto max-w-xl space-y-4 rounded-2xl border border-rose-200 bg-white p-8 text-center dark:border-rose-900 dark:bg-slate-900">
        <h1 className="text-xl font-bold text-slate-900 dark:text-white">{t("detail.cannotOpen")}</h1>
        <p className="text-sm text-rose-800 dark:text-rose-300" role="alert">
          {errMsg}
        </p>
        <Link
          to="/dashboard"
          className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          <span>{t("detail.backToOverview")}</span>
        </Link>
      </div>
    );
  }

  const fileInfo = fileQuery.data;
  const runs = versionHistoryQuery.data?.items ?? [];
  const docMetaEntries = Object.entries(analysis.extracted_doc_meta ?? {}).filter(
    ([, val]) => val !== null && val !== undefined && val !== "",
  );
  const backTarget = analysis.workspace_id
    ? `/documents?workspace_id=${encodeURIComponent(analysis.workspace_id)}`
    : "/dashboard";
  const displayTitle =
    analysis.original_filename ?? fileInfo?.original_filename ?? t("detail.defaultTitle");

  const setTab = (next: AnalysisTab): void => {
    const nextParams = new URLSearchParams(searchParams);
    nextParams.set("tab", next);
    setSearchParams(nextParams, { replace: true });
  };

  const availableTabs: Array<{ id: AnalysisTab; label: string; visible: boolean }> = [
    { id: "overview", label: t("detail.tabs.overview"), visible: true },
    { id: "exif", label: t("detail.tabs.exif"), visible: Boolean(analysis.exif_tree || isImage) },
    { id: "spans", label: t("detail.tabs.spans"), visible: !isImage },
    { id: "advisor", label: t("detail.tabs.advisor"), visible: isDone },
    {
      id: "compare",
      label: t("detail.tabs.compare"),
      visible: Boolean(analysis.document_id),
    },
    {
      id: "similarity",
      label: t("detail.tabs.similarity"),
      visible: Boolean(
        analysis.document_id &&
          analysis.document_version_id &&
          can("similarity:read", analysis.workspace_id ?? undefined),
      ),
    },
    {
      id: "review",
      label: t("detail.tabs.review"),
      visible: Boolean(analysis.document_id && (analysis.workspace_id || workspaceIdParam)),
    },
  ];

  const handleAnnotateSpan = (anchor: TextOffsetAnchor): void => {
    setPendingTextAnchor(anchor);
    setPendingImageAnchor(null);
    setTab("review");
  };

  const handleDrawImageBbox = (bbox: ImageBboxAnchor): void => {
    setPendingImageAnchor(bbox);
    setPendingTextAnchor(null);
    setTab("review");
  };

  const handleSelectAnnotationNote = (note: ReviewNoteOut): void => {
    setSelectedNoteId(note.id);
    if (note.anchor_type === "image_bbox") {
      setTab("overview");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link
            to={backTarget}
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-700 hover:underline dark:text-indigo-400"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t("detail.backToList")}</span>
          </Link>
          <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            {displayTitle}
          </h1>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
            {fileInfo ? `${formatCategory(fileInfo.file_category)} • ` : ""}
            {t("detail.metaSummary", {
              version: analysis.algorithm_version,
              createdAt: formatDateTime(analysis.created_at),
            })}
            {analysis.model_used ? ` • ${t("detail.modelUsed", { model: analysis.model_used })}` : ""}
          </p>

          <div className="mt-2 flex flex-wrap items-center gap-2">
            <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 text-xs font-semibold text-indigo-900 dark:bg-indigo-950 dark:text-indigo-200">
              {t("detail.runBadge", { runNo: analysis.run_no })}
            </span>
            {analysis.campaign_title && (
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                {analysis.campaign_title}
              </span>
            )}
            {analysis.ai_flag_threshold !== null && analysis.ai_flag_threshold !== undefined && (
              <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-900 dark:bg-amber-950 dark:text-amber-200">
                {t("detail.campaignThresholdBadge", { threshold: analysis.ai_flag_threshold })}
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {analysis.document_id && can("share:manage", analysis.workspace_id ?? undefined) && (
            <button
              type="button"
              onClick={() => setShareOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <Share2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("shareModal.title", { ns: "developer" })}</span>
            </button>
          )}
          {analysis.document_id && can("export:create", analysis.workspace_id ?? undefined) && (
            <button
              type="button"
              onClick={() => setExportPdfOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <FileDown className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("exportModal.exportPdfButton", { ns: "developer" })}</span>
            </button>
          )}
          {canRerun && (
            <button
              type="button"
              disabled={rerunMut.isPending || isInFlight(analysis)}
              onClick={() => rerunMut.mutate()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${rerunMut.isPending ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              <span>{rerunMut.isPending ? t("detail.rerunning") : t("detail.rerunButton")}</span>
            </button>
          )}

          {fileId && (
            <>
              <button
                type="button"
                disabled={deleteAnalysisMut.isPending}
                onClick={() => deleteAnalysisMut.mutate()}
                className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200 bg-white px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-900 dark:bg-slate-900 dark:text-rose-300"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("detail.deleteAnalysis")}</span>
              </button>
              <button
                type="button"
                disabled={deleteFileMut.isPending}
                onClick={() => deleteFileMut.mutate()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-3 py-2 text-xs font-semibold text-white hover:bg-rose-700"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("detail.deleteFileAndReport")}</span>
              </button>
            </>
          )}
        </div>
      </div>

      {runs.length > 1 && (
        <div
          className="flex flex-wrap items-center gap-2"
          role="group"
          aria-label={t("detail.runSwitcherAria")}
        >
          {runs.map((run) => {
            const active = run.id === analysis.id;
            return (
              <button
                key={run.id}
                type="button"
                aria-pressed={active}
                onClick={() => setSelectedRunId(run.id)}
                className={`rounded-lg border px-3 py-1 text-xs font-semibold transition ${
                  active
                    ? "border-indigo-600 bg-indigo-600 text-white"
                    : "border-slate-300 bg-white text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
                }`}
              >
                #{run.run_no} · {formatAnalysisStatus(run.status)}
                {run.ai_probability !== null ? ` (${run.ai_probability.toFixed(0)}%)` : ""}
              </button>
            );
          })}
        </div>
      )}

      {deleteError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
        >
          {deleteError}
        </div>
      )}

      <div
        role="note"
        aria-label={t("detail.disclaimerAria")}
        className="flex items-start gap-3 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-100"
      >
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700 dark:text-amber-400" aria-hidden="true" />
        <div className="space-y-1">
          <p className="font-semibold">{analysis.disclaimer || getDisclaimerFallback()}</p>
          {analysis.confidence !== null && (
            <p className="text-xs">
              {t("detail.confidencePrefix")}{" "}
              <strong className="tabular-nums">{analysis.confidence.toFixed(1)}%</strong>{" "}
              {t("detail.confidenceHint")}
            </p>
          )}
        </div>
      </div>

      {isInFlight(analysis) && (
        <div
          role="status"
          aria-live="polite"
          className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900"
        >
          <div className="flex items-center justify-between text-sm font-semibold text-slate-900 dark:text-white">
            <span>{formatAnalysisStatus(analysis.status)}...</span>
            <span className="tabular-nums">{analysis.progress}%</span>
          </div>
          <svg
            viewBox="0 0 100 6"
            preserveAspectRatio="none"
            className="mt-3 h-2.5 w-full overflow-hidden rounded-full"
            aria-hidden="true"
          >
            <rect x="0" y="0" width="100" height="6" rx="3" className="fill-slate-200 dark:fill-slate-800" />
            <rect
              x="0"
              y="0"
              width={Math.max(8, analysis.progress)}
              height="6"
              rx="3"
              className="fill-indigo-600 dark:fill-indigo-400"
            />
          </svg>
          <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">
            {t("detail.pollingHint")}
          </p>
        </div>
      )}

      {analysis.status === "failed" && (
        <div
          role="alert"
          className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
        >
          <p className="font-semibold">{t("detail.failedTitle")}</p>
          <p className="mt-1">
            {translateErrorCode(analysis.error_code ?? undefined, t("detail.failedFallback"))}
          </p>
        </div>
      )}

      {isDone && (
        <>
          <div
            role="tablist"
            aria-label={t("detail.tabsAria")}
            className="flex flex-wrap gap-2 border-b border-slate-200 pb-2 dark:border-slate-800"
          >
            {availableTabs
              .filter((tab) => tab.visible)
              .map((tab) => {
                const selected = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    onClick={() => setTab(tab.id)}
                    className={`rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                      selected
                        ? "bg-indigo-600 text-white"
                        : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                    }`}
                  >
                    {tab.label}
                  </button>
                );
              })}
          </div>

          {activeTab === "overview" && (
            <div role="tabpanel" className="space-y-6">
              <div className="grid gap-4 md:grid-cols-1">
                <ProbabilityGauge
                  label={t("detail.aiGaugeLabel")}
                  value={analysis.ai_probability}
                  subtitle={t("detail.aiGaugeSubtitle")}
                />
              </div>

              {(fileId || (analysis.workspace_id && analysis.document_id && analysis.document_version_id)) && (
                <AiDisclosureCard
                  analysisId={analysis.id}
                  fileId={fileId}
                  workspaceId={analysis.workspace_id}
                  documentId={analysis.document_id}
                  documentVersionId={analysis.document_version_id}
                  disclosure={analysis.ai_disclosure}
                  aiProbability={analysis.ai_probability}
                  confidence={analysis.confidence}
                />
              )}

              <FalsePositiveGuardCard guard={analysis.false_positive_guard} />

              {analysis.explanation && (
                <section
                  aria-label={t("detail.explanationAria")}
                  className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
                >
                  <div className="mb-2 flex items-center gap-2">
                    <Info className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
                    <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                      {t("detail.explanationTitle")}
                    </h2>
                  </div>
                  <p className="text-sm leading-relaxed text-slate-800 dark:text-slate-200">
                    {analysis.explanation}
                  </p>
                </section>
              )}

              {isImage || analysis.artifacts.length > 0 ? (
                <ImageHeatmapViewer
                  originalImageUrl={originalImageUrl}
                  artifacts={analysis.artifacts}
                  filename={displayTitle}
                  annotations={docNotesQuery.data?.items ?? []}
                  selectedNoteId={selectedNoteId}
                  draftBbox={pendingImageAnchor}
                  onDrawBbox={analysis.document_id ? handleDrawImageBbox : undefined}
                  onSelectAnnotation={(note) => {
                    setSelectedNoteId(note.id);
                    setTab("review");
                  }}
                />
              ) : (
                <DocumentSpansViewer
                  spans={analysis.suspicious_spans}
                  onAnnotateSpan={analysis.document_id ? handleAnnotateSpan : undefined}
                />
              )}

              <section aria-label={t("detail.signalsAria")} className="space-y-3">
                <h2 className="text-lg font-bold text-slate-900 dark:text-white">
                  {t("detail.signalsTitle", { count: analysis.signals.length })}
                </h2>
                <SignalList signals={analysis.signals} />
              </section>

              {docMetaEntries.length > 0 && (
                <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
                  <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                    {t("docMeta.title")}
                  </h2>
                  <dl className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                    {docMetaEntries.map(([k, v]) => (
                      <div
                        key={k}
                        className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-950"
                      >
                        <dt className="font-mono text-xs text-slate-500 dark:text-slate-400">{k}</dt>
                        <dd className="mt-0.5 break-words font-mono text-xs text-slate-900 dark:text-slate-100">
                          {Array.isArray(v) ? v.join(", ") : String(v)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </section>
              )}

              {analysis.remediation.length > 0 && (
                <section
                  aria-label={t("detail.remediationAria")}
                  className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
                >
                  <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                    {t("detail.remediationTitle")}
                  </h2>
                  <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                    {t("detail.remediationHint")}
                  </p>
                  <ul className="mt-4 space-y-2.5">
                    {analysis.remediation.map((step, idx) => {
                      const checked = Boolean(checkedSteps[idx]);
                      return (
                        <li key={`${step.title}-${idx}`}>
                          <button
                            type="button"
                            role="checkbox"
                            aria-checked={checked}
                            onClick={() =>
                              setCheckedSteps((prev) => ({ ...prev, [idx]: !prev[idx] }))
                            }
                            className={`flex w-full items-start gap-3 rounded-xl border p-3.5 text-left transition ${
                              checked
                                ? "border-emerald-200 bg-emerald-50/50 dark:border-emerald-900 dark:bg-emerald-950/30"
                                : "border-slate-200 bg-slate-50/70 hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-950/70 dark:hover:bg-slate-800/70"
                            }`}
                          >
                            {checked ? (
                              <CheckSquare
                                className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600 dark:text-emerald-400"
                                aria-hidden="true"
                              />
                            ) : (
                              <Square
                                className="mt-0.5 h-5 w-5 shrink-0 text-slate-400"
                                aria-hidden="true"
                              />
                            )}
                            <div className="flex-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <span
                                  className={`text-sm font-semibold ${
                                    checked
                                      ? "text-slate-500 line-through dark:text-slate-400"
                                      : "text-slate-900 dark:text-white"
                                  }`}
                                >
                                  {step.title}
                                </span>
                                <span
                                  className={`rounded-full px-2 py-0.5 text-xs font-semibold ${priorityBadgeClass(step.priority)}`}
                                >
                                  {formatPriority(step.priority)}
                                </span>
                              </div>
                              <p className="mt-1 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                                {step.description}
                              </p>
                            </div>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              )}

              {analysis.limitations.length > 0 && (
                <section
                  aria-label={t("detail.limitationsAria")}
                  className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
                >
                  <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                    {t("detail.limitationsTitle")}
                  </h2>
                  <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm text-slate-700 dark:text-slate-300">
                    {analysis.limitations.map((lim, i) => (
                      <li key={i}>{lim}</li>
                    ))}
                  </ul>
                </section>
              )}

              <ChatPanel analysisId={analysis.id} />
            </div>
          )}

          {activeTab === "exif" && (
            <div role="tabpanel">
              <ExifXmpTreeViewer exifTree={analysis.exif_tree} />
            </div>
          )}

          {activeTab === "spans" && (
            <div role="tabpanel">
              <DocumentSpansViewer
                spans={analysis.suspicious_spans}
                onAnnotateSpan={analysis.document_id ? handleAnnotateSpan : undefined}
              />
            </div>
          )}

          {activeTab === "advisor" && (
            <div role="tabpanel">
              <RevisionAdvisorTab analysisId={analysis.id} />
            </div>
          )}

          {activeTab === "compare" && analysis.document_id && (
            <div role="tabpanel">
              <VersionCompareTab
                documentId={analysis.document_id}
                workspaceId={analysis.workspace_id}
                currentVersionId={analysis.document_version_id}
              />
            </div>
          )}

          {activeTab === "similarity" &&
            analysis.document_id &&
            analysis.document_version_id &&
            can("similarity:read", analysis.workspace_id ?? undefined) && (
              <div role="tabpanel">
                <SimilarityTab
                  documentId={analysis.document_id}
                  versionId={analysis.document_version_id}
                  workspaceId={analysis.workspace_id}
                />
              </div>
            )}

          {activeTab === "review" &&
            analysis.document_id &&
            (analysis.workspace_id || workspaceIdParam) && (
              <div role="tabpanel" className="space-y-5">
                {isImage && originalImageUrl && (
                  <ImageHeatmapViewer
                    originalImageUrl={originalImageUrl}
                    artifacts={analysis.artifacts}
                    filename={displayTitle}
                    annotations={docNotesQuery.data?.items ?? []}
                    selectedNoteId={selectedNoteId}
                    draftBbox={pendingImageAnchor}
                    onDrawBbox={setPendingImageAnchor}
                    onSelectAnnotation={(note) => setSelectedNoteId(note.id)}
                  />
                )}
                <ReviewWorkspacePanel
                  documentId={analysis.document_id}
                  workspaceId={analysis.workspace_id ?? workspaceIdParam}
                  versionId={analysis.document_version_id}
                  mediaKind={isImage ? "image" : "document"}
                  pendingTextAnchor={pendingTextAnchor}
                  pendingImageAnchor={pendingImageAnchor}
                  selectedNoteId={selectedNoteId}
                  onSelectNote={handleSelectAnnotationNote}
                  onClearPendingAnchor={() => {
                    setPendingTextAnchor(null);
                    setPendingImageAnchor(null);
                  }}
                />
              </div>
            )}
        </>
      )}

      {!isDone &&
        activeTab === "review" &&
        analysis.document_id &&
        (analysis.workspace_id || workspaceIdParam) && (
          <div role="tabpanel">
            <ReviewWorkspacePanel
              documentId={analysis.document_id}
              workspaceId={analysis.workspace_id ?? workspaceIdParam}
              versionId={analysis.document_version_id}
              mediaKind={isImage ? "image" : "document"}
              pendingTextAnchor={pendingTextAnchor}
              pendingImageAnchor={pendingImageAnchor}
              selectedNoteId={selectedNoteId}
              onSelectNote={handleSelectAnnotationNote}
              onClearPendingAnchor={() => {
                setPendingTextAnchor(null);
                setPendingImageAnchor(null);
              }}
            />
          </div>
        )}

      {!isDone &&
        activeTab === "similarity" &&
        analysis.document_id &&
        analysis.document_version_id &&
        can("similarity:read", analysis.workspace_id ?? undefined) && (
          <div role="tabpanel">
            <SimilarityTab
              documentId={analysis.document_id}
              versionId={analysis.document_version_id}
              workspaceId={analysis.workspace_id}
            />
          </div>
        )}
      {shareOpen && analysis.document_id && (
        <ShareLinkModal
          documentId={analysis.document_id}
          documentVersionId={analysis.document_version_id}
          onClose={() => setShareOpen(false)}
        />
      )}

      {exportPdfOpen && analysis.document_id && (
        <ExportReportModal
          mode="pdf"
          documentId={analysis.document_id}
          documentVersionId={analysis.document_version_id}
          onClose={() => setExportPdfOpen(false)}
        />
      )}
    </div>
  );
}
