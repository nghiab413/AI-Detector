/**
 * Integrated Review Workspace Panel (Lock, Assignment, Decision, Appeal Resolution,
 * Author Appeal CTA, System Admin Override, Chronological Timeline & Positioned Notes).
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Gavel,
  Lock,
  Scale,
  ShieldAlert,
  Unlock,
  UserCheck,
  XCircle,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { formatDateTime, translateErrorCode } from "../../i18n/vi";
import { ApiError, listWorkspaceMembers } from "../../lib/apiClient";
import { useCan } from "../../lib/permissions";
import {
  acquireReviewLock,
  adminOverrideSubmission,
  assignDocumentReviewer,
  getAppealAttachmentDownloadUrl,
  getDocumentReviewSummary,
  releaseReviewLock,
  resolveAppeal,
  submitReviewDecision,
} from "../../lib/reviewApi";
import { useAuth } from "../../lib/useAuth";
import type {
  AppealResolution,
  ImageBboxAnchor,
  ReviewDecision,
  ReviewNoteOut,
  TextOffsetAnchor,
} from "../../schemas/review";
import { useToast } from "../ToastProvider";
import { AnnotationNotesPanel } from "./AnnotationNotesPanel";
import { AuthorAppealModal } from "./AuthorAppealModal";

export interface ReviewWorkspacePanelProps {
  documentId: string;
  workspaceId: string;
  versionId?: string | null;
  mediaKind?: "image" | "document" | null;
  pendingTextAnchor?: TextOffsetAnchor | null;
  pendingImageAnchor?: ImageBboxAnchor | null;
  selectedNoteId?: string | null;
  onSelectNote?: (note: ReviewNoteOut) => void;
  onClearPendingAnchor?: () => void;
}

function statusBadgeClass(status: string): string {
  switch (status) {
    case "approved":
      return "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200";
    case "rejected":
      return "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200";
    case "flagged":
      return "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200";
    case "appealed":
      return "bg-violet-100 text-violet-900 dark:bg-violet-950 dark:text-violet-200";
    default:
      return "bg-slate-100 text-slate-800 dark:bg-slate-800 dark:text-slate-200";
  }
}

export function ReviewWorkspacePanel({
  documentId,
  workspaceId,
  versionId,
  mediaKind,
  pendingTextAnchor,
  pendingImageAnchor,
  selectedNoteId,
  onSelectNote,
  onClearPendingAnchor,
}: ReviewWorkspacePanelProps): ReactNode {
  const { t } = useTranslation(["review", "errors"]);
  const { user } = useAuth();
  const { can } = useCan();
  const { pushToast } = useToast();
  const queryClient = useQueryClient();

  const isReviewer = can("review:decide", workspaceId);
  const isWorkspaceOwner = Boolean(
    user?.memberships.some((m) => m.workspace_id === workspaceId && m.is_owner),
  );
  const isSystemAdmin = user?.system_role === "admin";

  const [decision, setDecision] = useState<ReviewDecision>("approved");
  const [reason, setReason] = useState("");
  const [forceTakeover, setForceTakeover] = useState(false);

  const [appealDecision, setAppealDecision] = useState<AppealResolution>("overturned");
  const [resolutionNote, setResolutionNote] = useState("");

  const [appealModalOpen, setAppealModalOpen] = useState(false);

  const [overrideStatus, setOverrideStatus] = useState<"approved" | "rejected" | "pending_review">(
    "pending_review",
  );
  const [overrideFinal, setOverrideFinal] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");

  const summaryQuery = useQuery({
    queryKey: ["document-reviews", documentId],
    queryFn: () => getDocumentReviewSummary(documentId),
    enabled: Boolean(documentId),
  });

  const reviewersQuery = useQuery({
    queryKey: ["workspace-reviewers", workspaceId],
    queryFn: () => listWorkspaceMembers(workspaceId, { role: "reviewer", limit: 100 }),
    enabled: Boolean(workspaceId && isReviewer),
  });

  const invalidateReviewState = (): void => {
    void queryClient.invalidateQueries({ queryKey: ["document-reviews", documentId] });
    void queryClient.invalidateQueries({ queryKey: ["review-queue"] });
    void queryClient.invalidateQueries({ queryKey: ["workspace-document"] });
    void queryClient.invalidateQueries({ queryKey: ["documents"] });
  };

  const showApiError = (err: unknown): void => {
    const msg =
      err instanceof ApiError ? translateErrorCode(err.code, err.message) : t("errors:unknown");
    pushToast({ variant: "error", title: msg });
  };

  const lockMut = useMutation({
    mutationFn: () => acquireReviewLock(documentId),
    onSuccess: () => {
      pushToast({ variant: "success", title: t("review:workspace.lockAcquired") });
      invalidateReviewState();
    },
    onError: showApiError,
  });

  const unlockMut = useMutation({
    mutationFn: () => releaseReviewLock(documentId),
    onSuccess: () => {
      pushToast({ variant: "info", title: t("review:workspace.lockReleased") });
      invalidateReviewState();
    },
    onError: showApiError,
  });

  const assignMut = useMutation({
    mutationFn: (reviewerId: string | null) => assignDocumentReviewer(documentId, reviewerId),
    onSuccess: () => {
      pushToast({ variant: "success", title: t("review:workspace.assigneeSaved") });
      invalidateReviewState();
    },
    onError: showApiError,
  });

  const decideMut = useMutation({
    mutationFn: () =>
      submitReviewDecision(documentId, {
        decision,
        reason: reason.trim() || null,
        force_takeover: forceTakeover,
      }),
    onSuccess: () => {
      setReason("");
      setForceTakeover(false);
      pushToast({ variant: "success", title: t("review:workspace.decisionSaved") });
      invalidateReviewState();
    },
    onError: showApiError,
  });

  const resolveMut = useMutation({
    mutationFn: (appealId: string) =>
      resolveAppeal(appealId, {
        decision: appealDecision,
        resolution_note: resolutionNote.trim(),
      }),
    onSuccess: () => {
      setResolutionNote("");
      pushToast({ variant: "success", title: t("review:workspace.resolutionSaved") });
      invalidateReviewState();
    },
    onError: showApiError,
  });

  const overrideMut = useMutation({
    mutationFn: () =>
      adminOverrideSubmission(documentId, {
        target_status: overrideStatus,
        is_final: overrideFinal,
        reason: overrideReason.trim(),
      }),
    onSuccess: () => {
      setOverrideReason("");
      pushToast({ variant: "success", title: t("review:workspace.adminSaved") });
      invalidateReviewState();
    },
    onError: showApiError,
  });

  const handleDownloadAttachment = async (appealId: string, attachmentId: string): Promise<void> => {
    try {
      const res = await getAppealAttachmentDownloadUrl(appealId, attachmentId);
      window.open(res.download_url, "_blank", "noopener,noreferrer");
    } catch (err: unknown) {
      showApiError(err);
    }
  };

  if (summaryQuery.isLoading) {
    return (
      <div className="space-y-4" role="status">
        <div className="h-24 animate-pulse rounded-2xl bg-slate-200 dark:bg-slate-800" />
        <div className="h-44 animate-pulse rounded-2xl bg-slate-200 dark:bg-slate-800" />
      </div>
    );
  }

  const summary = summaryQuery.data;
  if (!summary) {
    return (
      <div
        role="alert"
        className="rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200"
      >
        {summaryQuery.error instanceof ApiError
          ? translateErrorCode(summaryQuery.error.code, summaryQuery.error.message)
          : t("errors:unknown")}
      </div>
    );
  }

  const openAppeal = summary.appeals.find((a) => a.status === "open") ?? null;
  const canDecideNow =
    isReviewer &&
    !summary.is_final &&
    (summary.submission_status === "pending_review" || summary.submission_status === "flagged");
  const lock = summary.review_lock;
  const lockedByOther = Boolean(lock?.is_active && !lock.is_locked_by_me);
  const needsReason =
    decision === "rejected" || (summary.submission_status === "flagged" && decision === "approved");
  const reviewers = reviewersQuery.data?.items ?? [];

  return (
    <div className="space-y-5">
      {/* Status Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-2.5">
          <Gavel className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
          <h2 className="text-base font-bold text-slate-900 dark:text-white">
            {t("review:workspace.title")}
          </h2>
          <span
            className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${statusBadgeClass(summary.submission_status)}`}
          >
            {t(`review:status.${summary.submission_status}`)}
          </span>
          {summary.is_final && (
            <span className="inline-flex items-center gap-1 rounded-full bg-slate-900 px-2.5 py-0.5 text-xs font-semibold text-white dark:bg-slate-100 dark:text-slate-900">
              <Lock className="h-3 w-3" aria-hidden="true" />
              <span>{t("review:queue.table.finalBadge")}</span>
            </span>
          )}
        </div>

        {/* Author Appeal CTA */}
        {!isReviewer && summary.submission_status === "rejected" && (
          <div className="flex flex-wrap items-center gap-3">
            {summary.can_appeal ? (
              <>
                {summary.appeal_deadline && (
                  <span className="text-xs text-slate-600 dark:text-slate-400">
                    {t("review:appeal.deadlineHint", {
                      deadline: formatDateTime(summary.appeal_deadline),
                      days: summary.appeal_window_days,
                    })}
                  </span>
                )}
                <button
                  type="button"
                  onClick={() => setAppealModalOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                >
                  <Scale className="h-4 w-4" aria-hidden="true" />
                  <span>{t("review:appeal.openButton")}</span>
                </button>
              </>
            ) : (
              <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
                {summary.appeal_disabled_reason === "APPEALS_DISABLED"
                  ? t("review:appeal.disabledHint")
                  : summary.appeal_disabled_reason === "APPEAL_WINDOW_EXPIRED"
                    ? t("review:appeal.expiredHint")
                    : null}
              </span>
            )}
          </div>
        )}
      </div>

      {/* Finalized Warning Banner */}
      {summary.is_final && (
        <div
          role="note"
          className="flex items-start gap-3 rounded-2xl border border-slate-300 bg-slate-50 p-4 text-sm text-slate-800 dark:border-slate-700 dark:bg-slate-900/80 dark:text-slate-200"
        >
          <Lock className="mt-0.5 h-5 w-5 shrink-0 text-slate-600 dark:text-slate-400" aria-hidden="true" />
          <div>
            <p className="font-semibold">{t("review:workspace.finalBannerTitle")}</p>
            <p className="mt-0.5 text-xs text-slate-600 dark:text-slate-400">
              {t("review:workspace.finalBannerBody")}
            </p>
          </div>
        </div>
      )}

      {/* Reviewer Lock & Assignment Card */}
      {isReviewer && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-3 flex items-center gap-2">
            <UserCheck className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
            <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
              {t("review:workspace.lockCardTitle")}
            </h3>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <div className="space-y-2">
              <p className="text-xs text-slate-700 dark:text-slate-300">
                {lock?.is_active && lock.locked_until
                  ? lock.is_locked_by_me
                    ? t("review:workspace.lockedByMeUntil", {
                        time: formatDateTime(lock.locked_until),
                      })
                    : t("review:workspace.lockedByOtherUntil", {
                        name: lock.locked_by_name || "—",
                        time: formatDateTime(lock.locked_until),
                      })
                  : t("review:workspace.unlocked")}
              </p>
              <div className="flex flex-wrap gap-2">
                {!lockedByOther && (
                  <button
                    type="button"
                    disabled={lockMut.isPending}
                    onClick={() => lockMut.mutate()}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-800 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-200"
                  >
                    <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>
                      {lock?.is_locked_by_me
                        ? t("review:workspace.renewLock")
                        : t("review:workspace.acquireLock")}
                    </span>
                  </button>
                )}
                {lock?.is_active && (lock.is_locked_by_me || isWorkspaceOwner) && (
                  <button
                    type="button"
                    disabled={unlockMut.isPending}
                    onClick={() => unlockMut.mutate()}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                  >
                    <Unlock className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{t("review:workspace.releaseLock")}</span>
                  </button>
                )}
              </div>
            </div>

            <div>
              <label
                htmlFor="doc-assignee-select"
                className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
              >
                {t("review:workspace.assigneeLabel")}
              </label>
              <select
                id="doc-assignee-select"
                value={summary.assigned_reviewer_id ?? ""}
                disabled={assignMut.isPending}
                onChange={(e) => assignMut.mutate(e.target.value || null)}
                className="mt-1.5 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              >
                <option value="">{t("review:queue.table.unassigned")}</option>
                {reviewers.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.display_name || m.email} ({m.email})
                  </option>
                ))}
              </select>
            </div>
          </div>
        </section>
      )}

      {/* Reviewer Decision Form */}
      {canDecideNow && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
            {t("review:workspace.decisionCardTitle")}
          </h3>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              decideMut.mutate();
            }}
            className="mt-3 space-y-4"
          >
            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                aria-pressed={decision === "approved"}
                onClick={() => setDecision("approved")}
                className={`inline-flex items-center gap-2 rounded-xl border px-4 py-2 text-xs font-semibold transition ${
                  decision === "approved"
                    ? "border-emerald-600 bg-emerald-600 text-white"
                    : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
                }`}
              >
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                <span>{t("review:workspace.decisionApprove")}</span>
              </button>
              <button
                type="button"
                aria-pressed={decision === "rejected"}
                onClick={() => setDecision("rejected")}
                className={`inline-flex items-center gap-2 rounded-xl border px-4 py-2 text-xs font-semibold transition ${
                  decision === "rejected"
                    ? "border-rose-600 bg-rose-600 text-white"
                    : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
                }`}
              >
                <XCircle className="h-4 w-4" aria-hidden="true" />
                <span>{t("review:workspace.decisionReject")}</span>
              </button>
            </div>

            <div>
              <label
                htmlFor="review-decision-reason"
                className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
              >
                {t("review:workspace.reasonLabel")}
              </label>
              {needsReason && (
                <p className="mt-0.5 text-xs text-amber-700 dark:text-amber-300">
                  {t("review:workspace.reasonHintRequired")}
                </p>
              )}
              <textarea
                id="review-decision-reason"
                rows={3}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder={t("review:workspace.reasonPlaceholder")}
                className="mt-1.5 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
            </div>

            {lockedByOther && isWorkspaceOwner && (
              <label className="inline-flex items-center gap-2 text-xs font-medium text-amber-800 dark:text-amber-200">
                <input
                  type="checkbox"
                  checked={forceTakeover}
                  onChange={(e) => setForceTakeover(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                />
                <span>{t("review:workspace.forceTakeoverLabel")}</span>
              </label>
            )}

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={
                  decideMut.isPending ||
                  (needsReason && reason.trim().length < 10) ||
                  (lockedByOther && !(isWorkspaceOwner && forceTakeover))
                }
                className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {t("review:workspace.submitDecision")}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Open Appeal Resolution Card (Reviewer only) */}
      {isReviewer && openAppeal && !summary.is_final && (
        <section className="rounded-2xl border border-violet-300 bg-violet-50/40 p-5 shadow-xs dark:border-violet-800 dark:bg-violet-950/30">
          <div className="flex items-center gap-2">
            <Scale className="h-5 w-5 text-violet-700 dark:text-violet-300" aria-hidden="true" />
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">
              {t("review:workspace.appealResolveTitle")}
            </h3>
          </div>
          <div className="mt-3 rounded-xl border border-violet-200 bg-white p-3.5 text-sm dark:border-violet-900 dark:bg-slate-900">
            <p className="text-xs font-semibold text-slate-600 dark:text-slate-400">
              {t("review:workspace.appealReasonLabel")} ({openAppeal.author_name || "—"})
            </p>
            <p className="mt-1 whitespace-pre-wrap text-slate-800 dark:text-slate-200">
              {openAppeal.reason}
            </p>
            {openAppeal.attachments.length > 0 && (
              <div className="mt-3 space-y-1.5">
                <p className="text-xs font-semibold text-slate-600 dark:text-slate-400">
                  {t("review:appeal.attachmentsTitle", { count: openAppeal.attachments.length })}
                </p>
                {openAppeal.attachments.map((att) => (
                  <div
                    key={att.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs dark:border-slate-800 dark:bg-slate-950"
                  >
                    <span className="font-medium text-slate-800 dark:text-slate-200">
                      {att.original_filename}
                    </span>
                    <div className="flex items-center gap-2">
                      <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[11px] font-semibold text-slate-800 dark:bg-slate-800 dark:text-slate-200">
                        {att.upload_status === "validated"
                          ? t("review:appeal.statusValidated")
                          : att.upload_status === "failed"
                            ? t("review:appeal.statusFailed")
                            : t("review:appeal.statusPending")}
                      </span>
                      {att.upload_status === "validated" && (
                        <button
                          type="button"
                          onClick={() => void handleDownloadAttachment(openAppeal.id, att.id)}
                          className="inline-flex items-center gap-1 font-semibold text-indigo-700 hover:underline dark:text-indigo-300"
                        >
                          <Download className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>{t("review:appeal.downloadAttachment")}</span>
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              resolveMut.mutate(openAppeal.id);
            }}
            className="mt-4 space-y-3"
          >
            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                aria-pressed={appealDecision === "overturned"}
                onClick={() => setAppealDecision("overturned")}
                className={`rounded-xl border px-3.5 py-2 text-xs font-semibold ${
                  appealDecision === "overturned"
                    ? "border-emerald-600 bg-emerald-600 text-white"
                    : "border-slate-300 bg-white text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                }`}
              >
                {t("review:workspace.appealOverturned")}
              </button>
              <button
                type="button"
                aria-pressed={appealDecision === "upheld"}
                onClick={() => setAppealDecision("upheld")}
                className={`rounded-xl border px-3.5 py-2 text-xs font-semibold ${
                  appealDecision === "upheld"
                    ? "border-rose-600 bg-rose-600 text-white"
                    : "border-slate-300 bg-white text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                }`}
              >
                {t("review:workspace.appealUpheld")}
              </button>
            </div>

            <div>
              <label
                htmlFor="appeal-resolution-note"
                className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
              >
                {t("review:workspace.resolutionNoteLabel")}
              </label>
              <textarea
                id="appeal-resolution-note"
                rows={3}
                value={resolutionNote}
                onChange={(e) => setResolutionNote(e.target.value)}
                placeholder={t("review:workspace.resolutionNotePlaceholder")}
                className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="inline-flex items-center gap-1.5 text-xs font-medium text-amber-800 dark:text-amber-300">
                <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{t("review:workspace.finalWarning")}</span>
              </p>
              <button
                type="submit"
                disabled={resolveMut.isPending || resolutionNote.trim().length < 10}
                className="rounded-xl bg-violet-700 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-800 disabled:opacity-50"
              >
                {t("review:workspace.submitResolution")}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* System Admin Override Card */}
      {isSystemAdmin && (
        <section className="rounded-2xl border border-rose-300 bg-rose-50/40 p-5 shadow-xs dark:border-rose-900 dark:bg-rose-950/20">
          <div className="flex items-center gap-2">
            <ShieldAlert className="h-5 w-5 text-rose-700 dark:text-rose-400" aria-hidden="true" />
            <h3 className="text-sm font-bold text-rose-950 dark:text-rose-200">
              {t("review:workspace.adminOverrideTitle")}
            </h3>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              overrideMut.mutate();
            }}
            className="mt-3 space-y-3"
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="admin-override-status"
                  className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
                >
                  {t("review:workspace.adminTargetStatus")}
                </label>
                <select
                  id="admin-override-status"
                  value={overrideStatus}
                  onChange={(e) =>
                    setOverrideStatus(e.target.value as "approved" | "rejected" | "pending_review")
                  }
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-900"
                >
                  <option value="pending_review">{t("review:status.pending_review")}</option>
                  <option value="approved">{t("review:status.approved")}</option>
                  <option value="rejected">{t("review:status.rejected")}</option>
                </select>
              </div>
              <label className="mt-5 inline-flex items-center gap-2 text-xs font-medium text-slate-800 dark:text-slate-200">
                <input
                  type="checkbox"
                  checked={overrideFinal}
                  onChange={(e) => setOverrideFinal(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-rose-600"
                />
                <span>{t("review:workspace.adminKeepFinal")}</span>
              </label>
            </div>
            <div>
              <label
                htmlFor="admin-override-reason"
                className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
              >
                {t("review:workspace.adminReasonLabel")}
              </label>
              <textarea
                id="admin-override-reason"
                rows={2}
                value={overrideReason}
                onChange={(e) => setOverrideReason(e.target.value)}
                placeholder={t("review:workspace.adminReasonPlaceholder")}
                className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={overrideMut.isPending || overrideReason.trim().length < 20}
                className="rounded-xl bg-rose-700 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-800 disabled:opacity-50"
              >
                {t("review:workspace.adminSubmit")}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Positioned & General Annotations */}
      <AnnotationNotesPanel
        documentId={documentId}
        workspaceId={workspaceId}
        versionId={versionId}
        mediaKind={mediaKind}
        isReviewer={isReviewer}
        isWorkspaceOwner={isWorkspaceOwner}
        pendingTextAnchor={pendingTextAnchor}
        pendingImageAnchor={pendingImageAnchor}
        selectedNoteId={selectedNoteId}
        onSelectNote={onSelectNote}
        onClearPendingAnchor={onClearPendingAnchor}
      />

      {/* Chronological Review & Appeal Timeline */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
          {t("review:workspace.timelineTitle")}
        </h3>

        {summary.reviews.length === 0 && summary.appeals.length === 0 ? (
          <p className="mt-3 rounded-xl border border-dashed border-slate-300 p-4 text-center text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400">
            {t("review:workspace.timelineEmpty")}
          </p>
        ) : (
          <div className="mt-3 space-y-3">
            {summary.reviews.map((rev) => (
              <div
                key={rev.id}
                className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs dark:border-slate-800 dark:bg-slate-950/60"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`rounded-full px-2.5 py-0.5 font-semibold ${statusBadgeClass(rev.decision)}`}
                    >
                      {t(`review:status.${rev.decision}`)}
                    </span>
                    <span className="font-semibold text-slate-900 dark:text-white">
                      {rev.reviewer_name || "—"}
                    </span>
                    {rev.is_admin_override && (
                      <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-semibold text-rose-800 dark:bg-rose-950 dark:text-rose-200">
                        {t("review:workspace.adminOverrideBadge")}
                      </span>
                    )}
                  </div>
                  <span className="text-slate-500 dark:text-slate-400">
                    {formatDateTime(rev.created_at)}
                  </span>
                </div>
                {rev.reason && (
                  <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700 dark:text-slate-300">
                    {rev.reason}
                  </p>
                )}
              </div>
            ))}

            {summary.appeals.map((ap) => (
              <div
                key={ap.id}
                className="rounded-xl border border-violet-200 bg-violet-50/40 p-3.5 text-xs dark:border-violet-900 dark:bg-violet-950/20"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded-full bg-violet-100 px-2.5 py-0.5 font-semibold text-violet-900 dark:bg-violet-950 dark:text-violet-200">
                      {t(`review:workspace.appealStatus.${ap.status}`)}
                    </span>
                    <span className="font-semibold text-slate-900 dark:text-white">
                      {ap.author_name || "—"}
                    </span>
                  </div>
                  <span className="text-slate-500 dark:text-slate-400">
                    {formatDateTime(ap.created_at)}
                  </span>
                </div>
                <p className="mt-2 whitespace-pre-wrap text-sm text-slate-800 dark:text-slate-200">
                  {ap.reason}
                </p>
                {ap.attachments.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-2">
                    {ap.attachments.map((att) => (
                      <div
                        key={att.id}
                        className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-1 dark:border-slate-700 dark:bg-slate-900"
                      >
                        <span>{att.original_filename}</span>
                        {att.upload_status === "validated" ? (
                          <button
                            type="button"
                            onClick={() => void handleDownloadAttachment(ap.id, att.id)}
                            className="font-semibold text-indigo-700 hover:underline dark:text-indigo-300"
                          >
                            {t("review:appeal.downloadAttachment")}
                          </button>
                        ) : (
                          <span className="text-[11px] text-slate-500">
                            (
                            {att.upload_status === "failed"
                              ? t("review:appeal.statusFailed")
                              : t("review:appeal.statusPending")}
                            )
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                )}
                {ap.resolution_note && (
                  <div className="mt-2 rounded-lg border border-slate-200 bg-white p-2.5 dark:border-slate-800 dark:bg-slate-900">
                    <p className="font-semibold text-slate-700 dark:text-slate-300">
                      {ap.resolved_by_name || "—"}{" "}
                      {ap.resolved_at ? `· ${formatDateTime(ap.resolved_at)}` : ""}
                    </p>
                    <p className="mt-1 whitespace-pre-wrap text-slate-700 dark:text-slate-300">
                      {ap.resolution_note}
                    </p>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <AuthorAppealModal
        documentId={documentId}
        open={appealModalOpen}
        onClose={() => setAppealModalOpen(false)}
        onSubmitted={invalidateReviewState}
      />
    </div>
  );
}
