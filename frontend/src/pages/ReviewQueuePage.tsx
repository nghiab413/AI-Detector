/**
 * Stitch S11 Review Queue Page:
 * URL-synced filters, status counter pills, isolated dual-axis AI & Similarity columns,
 * active lock badges, assignee tracking, and safe bulk actions with confirmation modal.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Clock,
  Copy,
  ExternalLink,
  Gavel,
  Lock,
  MessageSquare,
  RefreshCw,
  Search,
  UserCheck,
  X,
} from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { useToast } from "../components/ToastProvider";
import { translateErrorCode } from "../i18n/vi";
import {
  ApiError,
  listWorkspaceCampaigns,
  listWorkspaceMembers,
} from "../lib/apiClient";
import { bulkReviewQueueAction, listReviewQueue } from "../lib/reviewApi";
import { useAuth } from "../lib/useAuth";
import type { SubmissionStatus } from "../schemas/api";
import type { ReviewQueueSort } from "../schemas/review";

const PAGE_SIZE = 20;

const QUEUE_STATUS_TABS: readonly ("" | SubmissionStatus)[] = [
  "",
  "flagged",
  "appealed",
  "pending_review",
  "approved",
  "rejected",
];

function scoreToneClass(val: number | null | undefined): string {
  if (val === null || val === undefined) {
    return "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400";
  }
  if (val >= 70) return "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200";
  if (val >= 35) return "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200";
  return "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200";
}

function statusPillClass(status: SubmissionStatus): string {
  switch (status) {
    case "flagged":
      return "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200";
    case "appealed":
      return "bg-violet-100 text-violet-900 dark:bg-violet-950 dark:text-violet-200";
    case "approved":
      return "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200";
    case "rejected":
      return "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200";
    default:
      return "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200";
  }
}

export function ReviewQueuePage(): ReactNode {
  const { t } = useTranslation(["review", "errors"]);
  const { user } = useAuth();
  const { pushToast } = useToast();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();

  const reviewerWorkspaces = useMemo(
    () => (user?.memberships ?? []).filter((m) => m.role === "reviewer"),
    [user?.memberships],
  );

  const rawWsId = searchParams.get("workspaceId") ?? "";
  const activeWsId = useMemo(() => {
    if (reviewerWorkspaces.some((w) => w.workspace_id === rawWsId)) {
      return rawWsId;
    }
    return reviewerWorkspaces[0]?.workspace_id ?? "";
  }, [rawWsId, reviewerWorkspaces]);

  const statusFilter = (searchParams.get("status") ?? "") as "" | SubmissionStatus;
  const campaignId = searchParams.get("campaignId") ?? "";
  const assigneeMode = searchParams.get("assignee") ?? "";
  const minAiRaw = searchParams.get("minAi") ?? "";
  const minSimRaw = searchParams.get("minSim") ?? "";
  const lateOnly = searchParams.get("isLate") === "true";
  const searchQuery = searchParams.get("q") ?? "";
  const sort = (searchParams.get("sort") ?? "priority") as ReviewQueueSort;
  const page = Math.max(1, Number.parseInt(searchParams.get("page") ?? "1", 10) || 1);

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [bulkModal, setBulkModal] = useState<"assign" | "approve_unflagged" | null>(null);
  const [bulkAssigneeId, setBulkAssigneeId] = useState<string>("");
  const [bulkReason, setBulkReason] = useState<string>("");

  const updateParam = (patch: Record<string, string | null>): void => {
    const next = new URLSearchParams(searchParams);
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === "") {
        next.delete(k);
      } else {
        next.set(k, v);
      }
    }
    if (!("page" in patch)) {
      next.delete("page");
    }
    setSearchParams(next, { replace: true });
  };

  useEffect(() => {
    setSelectedIds([]);
  }, [activeWsId, statusFilter, campaignId, page]);

  const campaignsQuery = useQuery({
    queryKey: ["workspace-campaigns", activeWsId],
    queryFn: () => listWorkspaceCampaigns(activeWsId, { limit: 100 }),
    enabled: Boolean(activeWsId),
  });

  const reviewersQuery = useQuery({
    queryKey: ["workspace-reviewers", activeWsId],
    queryFn: () => listWorkspaceMembers(activeWsId, { role: "reviewer", limit: 100 }),
    enabled: Boolean(activeWsId),
  });

  const queueQuery = useQuery({
    queryKey: [
      "review-queue",
      activeWsId,
      statusFilter,
      campaignId,
      assigneeMode,
      minAiRaw,
      minSimRaw,
      lateOnly,
      searchQuery,
      sort,
      page,
    ],
    queryFn: () =>
      listReviewQueue(activeWsId, {
        status: statusFilter || undefined,
        campaignId: campaignId || undefined,
        assignedTo:
          assigneeMode === "mine"
            ? user?.id
            : assigneeMode && assigneeMode !== "unassigned"
              ? assigneeMode
              : undefined,
        unassignedOnly: assigneeMode === "unassigned",
        minAi: minAiRaw ? Number(minAiRaw) : undefined,
        minSimilarity: minSimRaw ? Number(minSimRaw) : undefined,
        isLate: lateOnly ? true : undefined,
        q: searchQuery || undefined,
        sort,
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE,
      }),
    enabled: Boolean(activeWsId),
  });

  const bulkMut = useMutation({
    mutationFn: () => {
      if (!bulkModal) throw new Error("Missing action");
      return bulkReviewQueueAction(activeWsId, {
        action: bulkModal,
        document_ids: selectedIds,
        assigned_reviewer_id: bulkModal === "assign" ? bulkAssigneeId || null : undefined,
        reason: bulkModal === "approve_unflagged" ? bulkReason.trim() || null : undefined,
      });
    },
    onSuccess: (res) => {
      pushToast({
        variant: "success",
        title: t("review:queue.bulk.resultToast", {
          ok: res.succeeded_ids.length,
          skipped: res.skipped.length,
        }),
      });
      setSelectedIds([]);
      setBulkModal(null);
      setBulkReason("");
      void queryClient.invalidateQueries({ queryKey: ["review-queue"] });
    },
    onError: (err: unknown) => {
      const msg =
        err instanceof ApiError ? translateErrorCode(err.code, err.message) : t("errors:unknown");
      pushToast({ variant: "error", title: msg });
    },
  });

  if (reviewerWorkspaces.length === 0) {
    return (
      <section className="rounded-2xl border border-slate-200 bg-white p-8 text-center dark:border-slate-800 dark:bg-slate-900">
        <Gavel className="mx-auto h-10 w-10 text-slate-400" aria-hidden="true" />
        <h1 className="mt-3 text-lg font-bold text-slate-900 dark:text-white">
          {t("review:queue.title")}
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          {t("review:queue.noReviewerWorkspaces")}
        </p>
      </section>
    );
  }

  const data = queueQuery.data;
  const items = data?.items ?? [];
  const counts = data?.counts;
  const total = data?.total ?? 0;
  const allPageSelected = items.length > 0 && items.every((it) => selectedIds.includes(it.document_id));
  const reviewers = reviewersQuery.data?.items ?? [];
  const campaigns = campaignsQuery.data?.items ?? [];

  const toggleAllOnPage = (): void => {
    if (allPageSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(items.map((it) => it.document_id));
    }
  };

  const toggleOne = (docId: string): void => {
    setSelectedIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId],
    );
  };

  const countForTab = (tab: "" | SubmissionStatus): number => {
    if (!counts) return 0;
    if (tab === "") return counts.total;
    if (tab === "flagged") return counts.flagged;
    if (tab === "appealed") return counts.appealed;
    if (tab === "pending_review") return counts.pending_review;
    if (tab === "approved") return counts.approved;
    if (tab === "rejected") return counts.rejected;
    return 0;
  };

  return (
    <div className="space-y-5">
      {/* Page Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <Gavel className="h-6 w-6 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
            <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
              {t("review:queue.title")}
            </h1>
          </div>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            {t("review:queue.subtitle")}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor="rq-workspace-select">
            {t("review:queue.workspaceSelectLabel")}
          </label>
          <select
            id="rq-workspace-select"
            value={activeWsId}
            onChange={(e) =>
              updateParam({ workspaceId: e.target.value, campaignId: null, assignee: null })
            }
            className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
          >
            {reviewerWorkspaces.map((ws) => (
              <option key={ws.workspace_id} value={ws.workspace_id}>
                {ws.workspace_name}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => void queueQuery.refetch()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${queueQuery.isFetching ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            <span>{t("review:queue.refresh")}</span>
          </button>
        </div>
      </div>

      {/* Status Counter Pills */}
      <div
        role="tablist"
        aria-label={t("review:queue.table.status")}
        className="flex flex-wrap gap-2"
      >
        {QUEUE_STATUS_TABS.map((tab) => {
          const active = statusFilter === tab;
          const label = tab === "" ? t("review:queue.allStatuses") : t(`review:status.${tab}`);
          return (
            <button
              key={tab || "all"}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => updateParam({ status: tab || null })}
              className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold transition ${
                active
                  ? "border-indigo-600 bg-indigo-600 text-white"
                  : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              <span>{label}</span>
              <span
                className={`rounded-full px-1.5 py-0.5 text-[11px] tabular-nums ${
                  active
                    ? "bg-white/20 text-white"
                    : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                }`}
              >
                {countForTab(tab)}
              </span>
            </button>
          );
        })}
      </div>

      {/* Filter Bar */}
      <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
              aria-hidden="true"
            />
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => updateParam({ q: e.target.value })}
              placeholder={t("review:queue.searchPlaceholder")}
              aria-label={t("review:queue.searchPlaceholder")}
              className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-9 pr-3 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
          </div>

          <select
            aria-label={t("review:queue.table.campaign")}
            value={campaignId}
            onChange={(e) => updateParam({ campaignId: e.target.value || null })}
            className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          >
            <option value="">{t("review:queue.campaignAll")}</option>
            {campaigns.map((c) => (
              <option key={c.id} value={c.id}>
                {c.title}
              </option>
            ))}
          </select>

          <select
            aria-label={t("review:queue.table.assignee")}
            value={assigneeMode}
            onChange={(e) => updateParam({ assignee: e.target.value || null })}
            className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          >
            <option value="">{t("review:queue.assigneeAll")}</option>
            <option value="mine">{t("review:queue.assigneeMine")}</option>
            <option value="unassigned">{t("review:queue.assigneeUnassigned")}</option>
            {reviewers.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {m.display_name || m.email}
              </option>
            ))}
          </select>

          <select
            aria-label={t("review:queue.sortLabel")}
            value={sort}
            onChange={(e) => updateParam({ sort: e.target.value })}
            className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          >
            <option value="priority">{t("review:queue.sortPriority")}</option>
            <option value="ai_desc">{t("review:queue.sortAiDesc")}</option>
            <option value="similarity_desc">{t("review:queue.sortSimDesc")}</option>
            <option value="created_desc">{t("review:queue.sortCreatedDesc")}</option>
            <option value="created_asc">{t("review:queue.sortCreatedAsc")}</option>
          </select>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-3">
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-700 dark:text-slate-300">
            <span>{t("review:queue.minAiLabel")}</span>
            <input
              type="number"
              min={0}
              max={100}
              value={minAiRaw}
              onChange={(e) => updateParam({ minAi: e.target.value || null })}
              className="w-16 rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-700 dark:text-slate-300">
            <span>{t("review:queue.minSimLabel")}</span>
            <input
              type="number"
              min={0}
              max={100}
              value={minSimRaw}
              onChange={(e) => updateParam({ minSim: e.target.value || null })}
              className="w-16 rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-950"
            />
          </label>
          <label className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-700 dark:text-slate-300">
            <input
              type="checkbox"
              checked={lateOnly}
              onChange={(e) => updateParam({ isLate: e.target.checked ? "true" : null })}
              className="h-4 w-4 rounded border-slate-300 text-indigo-600"
            />
            <span>{t("review:queue.lateOnly")}</span>
          </label>
          {(statusFilter || campaignId || assigneeMode || minAiRaw || minSimRaw || lateOnly || searchQuery) && (
            <button
              type="button"
              onClick={() =>
                setSearchParams(activeWsId ? { workspaceId: activeWsId } : {}, { replace: true })
              }
              className="ml-auto text-xs font-semibold text-indigo-700 hover:underline dark:text-indigo-300"
            >
              {t("review:queue.clearFilters")}
            </button>
          )}
        </div>
      </section>

      {/* Safe Bulk Action Bar */}
      {selectedIds.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-indigo-200 bg-indigo-50/80 px-4 py-3 dark:border-indigo-900 dark:bg-indigo-950/50">
          <span className="text-xs font-bold text-indigo-950 dark:text-indigo-100">
            {t("review:queue.bulk.selectedCount", { count: selectedIds.length })}
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setBulkModal("assign")}
              className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-300 bg-white px-3 py-1.5 text-xs font-semibold text-indigo-800 hover:bg-indigo-50 dark:border-indigo-700 dark:bg-slate-900 dark:text-indigo-200"
            >
              <UserCheck className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("review:queue.bulk.assignButton")}</span>
            </button>
            <button
              type="button"
              onClick={() => setBulkModal("approve_unflagged")}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
            >
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("review:queue.bulk.approveUnflaggedButton")}</span>
            </button>
            <button
              type="button"
              onClick={() => setSelectedIds([])}
              className="rounded-xl px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:text-slate-900 dark:text-slate-300"
            >
              {t("review:queue.bulk.clearSelection")}
            </button>
          </div>
        </div>
      )}

      {/* Queue Table */}
      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900">
        {queueQuery.isLoading ? (
          <div className="space-y-2 p-6" role="status">
            <div className="h-10 animate-pulse rounded-lg bg-slate-200 dark:bg-slate-800" />
            <div className="h-10 animate-pulse rounded-lg bg-slate-200 dark:bg-slate-800" />
          </div>
        ) : items.length === 0 ? (
          <div className="p-10 text-center">
            <p className="text-sm font-semibold text-slate-900 dark:text-white">
              {t("review:queue.emptyTitle")}
            </p>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {t("review:queue.emptyBody")}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-400">
                <tr>
                  <th className="w-10 px-4 py-3">
                    <input
                      type="checkbox"
                      checked={allPageSelected}
                      onChange={toggleAllOnPage}
                      aria-label={t("review:queue.table.selectAll")}
                      className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                    />
                  </th>
                  <th className="px-4 py-3 font-semibold">{t("review:queue.table.submission")}</th>
                  <th className="px-4 py-3 font-semibold">{t("review:queue.table.campaign")}</th>
                  <th className="px-4 py-3 font-semibold">{t("review:queue.table.aiAxis")}</th>
                  <th className="px-4 py-3 font-semibold">{t("review:queue.table.simAxis")}</th>
                  <th className="px-4 py-3 font-semibold">{t("review:queue.table.status")}</th>
                  <th className="px-4 py-3 font-semibold">{t("review:queue.table.assignee")}</th>
                  <th className="px-4 py-3 text-right font-semibold">
                    {t("review:queue.table.actions")}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {items.map((item) => {
                  const reviewUrl = `/documents/${encodeURIComponent(item.document_id)}/analysis?workspaceId=${encodeURIComponent(item.workspace_id)}&tab=review`;
                  return (
                    <tr
                      key={item.document_id}
                      className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40"
                    >
                      <td className="px-4 py-3.5 align-top">
                        <input
                          type="checkbox"
                          checked={selectedIds.includes(item.document_id)}
                          onChange={() => toggleOne(item.document_id)}
                          aria-label={t("review:queue.table.selectOne", { title: item.title })}
                          className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                        />
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <Link
                          to={reviewUrl}
                          className="font-semibold text-slate-900 hover:text-indigo-600 dark:text-white dark:hover:text-indigo-400"
                        >
                          {item.title}
                        </Link>
                        <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                          {item.owner_name || "—"}
                        </p>
                        <div className="mt-1.5 flex flex-wrap gap-1">
                          {item.blind_grading_active && (
                            <span className="inline-flex rounded-full bg-violet-100 px-2 py-0.5 text-[10px] font-semibold text-violet-900 dark:bg-violet-950 dark:text-violet-200">
                              {t("queue.table.blindBadge", { ns: "review" })}
                            </span>
                          )}
                          {item.is_late && (
                            <span className="inline-flex items-center gap-0.5 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900 dark:bg-amber-950 dark:text-amber-200">
                              <Clock className="h-2.5 w-2.5" aria-hidden="true" />
                              {t("review:queue.table.lateBadge")}
                            </span>
                          )}
                          {item.has_cross_author_duplicate && (
                            <span className="inline-flex items-center gap-0.5 rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-semibold text-rose-900 dark:bg-rose-950 dark:text-rose-200">
                              <Copy className="h-2.5 w-2.5" aria-hidden="true" />
                              {t("review:queue.table.dupBadge")}
                            </span>
                          )}
                          {item.notes_count > 0 && (
                            <span className="inline-flex items-center gap-0.5 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                              <MessageSquare className="h-2.5 w-2.5" aria-hidden="true" />
                              {t("review:queue.table.notesCount", { count: item.notes_count })}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3.5 align-top text-slate-700 dark:text-slate-300">
                        {item.campaign_title || "—"}
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <span
                          className={`inline-block rounded-lg px-2 py-1 font-mono font-semibold tabular-nums ${scoreToneClass(item.ai_probability)}`}
                        >
                          {item.ai_probability !== null && item.ai_probability !== undefined
                            ? `${item.ai_probability.toFixed(1)}%`
                            : t("review:queue.table.noScore")}
                        </span>
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <span
                          className={`inline-block rounded-lg px-2 py-1 font-mono font-semibold tabular-nums ${scoreToneClass(item.similarity_score)}`}
                        >
                          {item.similarity_score !== null && item.similarity_score !== undefined
                            ? `${item.similarity_score.toFixed(1)}%`
                            : t("review:queue.table.noScore")}
                        </span>
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <div className="flex flex-col items-start gap-1">
                          <span
                            className={`rounded-full px-2.5 py-0.5 font-semibold ${statusPillClass(item.submission_status)}`}
                          >
                            {t(`review:status.${item.submission_status}`)}
                          </span>
                          {item.is_final && (
                            <span className="inline-flex items-center gap-0.5 text-[10px] font-semibold text-slate-600 dark:text-slate-400">
                              <Lock className="h-2.5 w-2.5" aria-hidden="true" />
                              {t("review:queue.table.finalBadge")}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <p className="text-slate-800 dark:text-slate-200">
                          {item.assigned_reviewer_name || t("review:queue.table.unassigned")}
                        </p>
                        {item.review_lock.is_active && (
                          <span className="mt-1 inline-flex items-center gap-1 rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-semibold text-indigo-900 dark:bg-indigo-950 dark:text-indigo-200">
                            <Lock className="h-2.5 w-2.5" aria-hidden="true" />
                            {item.review_lock.is_locked_by_me
                              ? t("review:queue.table.lockedByMe")
                              : t("review:queue.table.lockedByOther", {
                                  name: item.review_lock.locked_by_name || "—",
                                })}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3.5 text-right align-top">
                        <Link
                          to={reviewUrl}
                          className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 font-semibold text-white hover:bg-indigo-700"
                        >
                          <span>{t("review:queue.table.openReview")}</span>
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        {total > PAGE_SIZE && (
          <div className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-xs text-slate-600 dark:border-slate-800 dark:text-slate-400">
            <span>
              {t("review:queue.pagination", {
                from: (page - 1) * PAGE_SIZE + 1,
                to: Math.min(page * PAGE_SIZE, total),
                total,
              })}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => updateParam({ page: String(page - 1) })}
                className="rounded-lg border border-slate-300 px-3 py-1 font-semibold disabled:opacity-40 dark:border-slate-700"
              >
                {t("review:queue.prev")}
              </button>
              <button
                type="button"
                disabled={page * PAGE_SIZE >= total}
                onClick={() => updateParam({ page: String(page + 1) })}
                className="rounded-lg border border-slate-300 px-3 py-1 font-semibold disabled:opacity-40 dark:border-slate-700"
              >
                {t("review:queue.next")}
              </button>
            </div>
          </div>
        )}
      </section>

      {/* Bulk Confirmation Modal */}
      {bulkModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="bulk-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
        >
          <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-xl dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-start justify-between">
              <h2 id="bulk-modal-title" className="text-base font-bold text-slate-900 dark:text-white">
                {t("review:queue.bulk.confirmTitle")}
              </h2>
              <button
                type="button"
                onClick={() => setBulkModal(null)}
                aria-label={t("review:queue.bulk.cancel")}
                className="rounded-lg p-1 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-slate-600 dark:text-slate-400">
              {bulkModal === "assign"
                ? t("review:queue.bulk.confirmAssignBody", { count: selectedIds.length })
                : t("review:queue.bulk.confirmApproveBody")}
            </p>

            {bulkModal === "assign" ? (
              <div className="mt-4">
                <label
                  htmlFor="bulk-assignee-select"
                  className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
                >
                  {t("review:queue.bulk.assigneeField")}
                </label>
                <select
                  id="bulk-assignee-select"
                  value={bulkAssigneeId}
                  onChange={(e) => setBulkAssigneeId(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                >
                  <option value="">{t("review:queue.bulk.unassignOption")}</option>
                  {reviewers.map((m) => (
                    <option key={m.user_id} value={m.user_id}>
                      {m.display_name || m.email} ({m.email})
                    </option>
                  ))}
                </select>
              </div>
            ) : (
              <div className="mt-4">
                <label
                  htmlFor="bulk-reason-input"
                  className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
                >
                  {t("review:queue.bulk.reasonField")}
                </label>
                <textarea
                  id="bulk-reason-input"
                  rows={2}
                  value={bulkReason}
                  onChange={(e) => setBulkReason(e.target.value)}
                  placeholder={t("review:queue.bulk.reasonPlaceholder")}
                  className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
            )}

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setBulkModal(null)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-xs font-semibold text-slate-700 dark:border-slate-700 dark:text-slate-200"
              >
                {t("review:queue.bulk.cancel")}
              </button>
              <button
                type="button"
                disabled={bulkMut.isPending}
                onClick={() => bulkMut.mutate()}
                className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {t("review:queue.bulk.confirm")}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
