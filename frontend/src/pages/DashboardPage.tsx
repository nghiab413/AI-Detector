/** Dashboard listing user-owned analyses with filters, pagination, and safe deletion. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  Calendar,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  ExternalLink,
  FileText,
  FolderKanban,
  Image as ImageIcon,
  Plus,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { formatAnalysisStatus, formatCategory, formatDateTime } from "../i18n/vi";
import { ApiError, deleteAnalysis, listAnalyses } from "../lib/apiClient";
import { useCan } from "../lib/permissions";
import type { AnalysisListItem } from "../schemas/api";

const PAGE_SIZE = 10;

function statusPillClass(status: AnalysisListItem["status"]): string {
  switch (status) {
    case "done":
      return "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200";
    case "running":
    case "queued":
      return "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200";
    case "failed":
      return "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200";
  }
}

function disclosurePillClass(alignment: AnalysisListItem["disclosure_alignment"]): string {
  switch (alignment) {
    case "consistent":
      return "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200";
    case "mismatch_high":
      return "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200";
    case "mismatch_moderate":
      return "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200";
    default:
      return "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
  }
}

export function DashboardPage(): ReactNode {
  const { t } = useTranslation("dashboard");
  const { t: tc } = useTranslation("common");
  const { can } = useCan();
  const queryClient = useQueryClient();
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [sortBy, setSortBy] = useState<"created_at" | "ai_probability">(
    "created_at",
  );
  const [page, setPage] = useState(0);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ["analyses", { categoryFilter, statusFilter, sortBy, page }],
    queryFn: () =>
      listAnalyses({
        file_category: categoryFilter || undefined,
        status: statusFilter || undefined,
        sort_by: sortBy,
        sort_order: "desc",
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      }),
    refetchInterval: (q) => {
      const hasActive = q.state.data?.items.some(
        (item) => item.status === "queued" || item.status === "running",
      );
      return hasActive ? 3000 : false;
    },
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => deleteAnalysis(id),
    onSuccess: () => {
      setConfirmDeleteId(null);
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["analyses"] });
    },
    onError: (err: unknown) => {
      setActionError(err instanceof ApiError ? err.message : t("errors.deleteFailed"));
    },
  });

  const total = query.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const items = query.data?.items ?? [];

  const activeCount = items.filter((it) => it.status === "queued" || it.status === "running").length;
  const highAiCount = items.filter(
    (it) => it.ai_probability !== null && it.ai_probability >= 70,
  ).length;
  const mismatchCount = items.filter(
    (it) =>
      it.disclosure_alignment === "mismatch_high" ||
      it.disclosure_alignment === "mismatch_moderate",
  ).length;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            {t("title")}
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            {t("subtitle")}
          </p>
        </div>

        <Link
          to="/upload"
          className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700"
        >
          <Plus className="h-4 w-4" aria-hidden="true" />
          <span>{t("uploadButton")}</span>
        </Link>
      </div>

      {/* KPI Summary Strip */}
      <section aria-label={t("kpi.sectionAria")} className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>{t("kpi.totalAnalyses")}</span>
            <FileText className="h-4 w-4 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
          </div>
          <p className="mt-2 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
            {total}
          </p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>{t("kpi.inProgress")}</span>
            <Activity className="h-4 w-4 text-sky-600 dark:text-sky-400" aria-hidden="true" />
          </div>
          <p className="mt-2 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
            {activeCount}
          </p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>{t("kpi.highAiPage")}</span>
            <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400" aria-hidden="true" />
          </div>
          <p className="mt-2 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
            {highAiCount}
          </p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>{t("kpi.disclosureGaps")}</span>
            <ShieldAlert className="h-4 w-4 text-rose-600 dark:text-rose-400" aria-hidden="true" />
          </div>
          <p className="mt-2 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
            {mismatchCount}
          </p>
        </div>
      </section>

      {/* RBAC Quick Shortcuts */}
      <section aria-label={t("shortcuts.sectionAria")} className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {can("document:read") && (
          <Link
            to="/documents"
            className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-xs font-semibold text-slate-800 transition hover:border-indigo-400 hover:bg-indigo-50/40 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:border-indigo-500"
          >
            <FolderKanban className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
            <span className="truncate">{t("shortcuts.documents")}</span>
          </Link>
        )}
        {can("campaign:read") && (
          <Link
            to="/campaigns"
            className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-xs font-semibold text-slate-800 transition hover:border-indigo-400 hover:bg-indigo-50/40 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:border-indigo-500"
          >
            <ClipboardList className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
            <span className="truncate">{t("shortcuts.campaigns")}</span>
          </Link>
        )}
        {can("calendar:read") && (
          <Link
            to="/calendar"
            className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-xs font-semibold text-slate-800 transition hover:border-indigo-400 hover:bg-indigo-50/40 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:border-indigo-500"
          >
            <Calendar className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
            <span className="truncate">{t("shortcuts.calendar")}</span>
          </Link>
        )}
        {can("review:read") && (
          <Link
            to="/review-queue"
            className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-white px-3.5 py-3 text-xs font-semibold text-slate-800 transition hover:border-indigo-400 hover:bg-indigo-50/40 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:border-indigo-500"
          >
            <CheckSquare className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
            <span className="truncate">{t("shortcuts.reviewQueue")}</span>
          </Link>
        )}
      </section>

      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
          <span>{t("filters.categoryLabel")}</span>
          <select
            value={categoryFilter}
            onChange={(e) => {
              setCategoryFilter(e.target.value);
              setPage(0);
            }}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          >
            <option value="">{t("filters.all")}</option>
            <option value="image">{t("filters.image")}</option>
            <option value="pdf">{t("filters.pdf")}</option>
            <option value="docx">{t("filters.docx")}</option>
          </select>
        </label>

        <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
          <span>{t("filters.statusLabel")}</span>
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setPage(0);
            }}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          >
            <option value="">{t("filters.all")}</option>
            <option value="done">{formatAnalysisStatus("done")}</option>
            <option value="running">{formatAnalysisStatus("running")}</option>
            <option value="queued">{formatAnalysisStatus("queued")}</option>
            <option value="failed">{formatAnalysisStatus("failed")}</option>
          </select>
        </label>

        <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
          <span>{t("filters.sortLabel")}</span>
          <select
            value={sortBy}
            onChange={(e) => {
              setSortBy(
                e.target.value as "created_at" | "ai_probability",
              );
              setPage(0);
            }}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          >
            <option value="created_at">{t("filters.sortNewest")}</option>
            <option value="ai_probability">{t("filters.sortHighestAi")}</option>
          </select>
        </label>
      </div>

      {actionError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
        >
          {actionError}
        </div>
      )}

      {query.isLoading ? (
        <div className="space-y-3" role="status" aria-label={t("table.loadingAria")}>
          {[1, 2, 3].map((n) => (
            <div
              key={n}
              className="h-20 animate-pulse rounded-2xl border border-slate-200 bg-slate-200/70 dark:border-slate-800 dark:bg-slate-800/50"
            />
          ))}
        </div>
      ) : query.isError ? (
        <div
          role="alert"
          className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
        >
          {query.error instanceof ApiError
            ? query.error.message
            : t("errors.loadFailed")}
        </div>
      ) : items.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-14 text-center dark:border-slate-700 dark:bg-slate-900">
          <p className="text-base font-semibold text-slate-900 dark:text-white">
            {t("empty.title")}
          </p>
          <p className="mt-1 max-w-md text-sm text-slate-600 dark:text-slate-400">
            {t("empty.description")}
          </p>
          <Link
            to="/upload"
            className="mt-5 inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            <span>{t("empty.cta")}</span>
          </Link>
        </div>
      ) : (
        <>
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <table className="min-w-full divide-y divide-slate-200 text-left text-sm dark:divide-slate-800">
              <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-600 dark:bg-slate-950 dark:text-slate-400">
                <tr>
                  <th scope="col" className="px-4 py-3">{t("table.file")}</th>
                  <th scope="col" className="px-4 py-3">{t("table.status")}</th>
                  <th scope="col" className="px-4 py-3">{t("table.aiPercent")}</th>
                  <th scope="col" className="px-4 py-3">{t("table.disclosure")}</th>
                  <th scope="col" className="px-4 py-3">{t("table.createdAt")}</th>
                  <th scope="col" className="px-4 py-3 text-right">{t("table.actions")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {items.map((item) => (
                  <tr
                    key={item.id}
                    className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40"
                  >
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-2.5">
                        {item.file_category === "image" ? (
                          <ImageIcon
                            className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400"
                            aria-hidden="true"
                          />
                        ) : (
                          <FileText
                            className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400"
                            aria-hidden="true"
                          />
                        )}
                        <div className="min-w-0">
                          <Link
                            to={`/analyses/${item.id}`}
                            className="block max-w-xs truncate font-semibold text-slate-900 hover:text-indigo-700 dark:text-white dark:hover:text-indigo-300"
                          >
                            {item.original_filename}
                          </Link>
                          <span className="text-xs text-slate-500 dark:text-slate-400">
                            {formatCategory(item.file_category)}
                          </span>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <span
                        className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${statusPillClass(item.status)}`}
                      >
                        {formatAnalysisStatus(item.status)}
                      </span>
                    </td>
                    <td className="px-4 py-3.5 font-semibold tabular-nums text-slate-900 dark:text-white">
                      {item.ai_probability !== null ? `${item.ai_probability.toFixed(1)}%` : "—"}
                    </td>
                    <td className="px-4 py-3.5">
                      <span
                        className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${disclosurePillClass(item.disclosure_alignment)}`}
                      >
                        {t(`disclosureAlignment.${item.disclosure_alignment}`)}
                      </span>
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-600 dark:text-slate-400">
                      {formatDateTime(item.created_at)}
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <div className="inline-flex items-center gap-2">
                        <Link
                          to={`/analyses/${item.id}`}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                        >
                          <span>{tc("actions.view")}</span>
                          <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                        </Link>
                        {confirmDeleteId === item.id ? (
                          <div className="inline-flex items-center gap-1">
                            <button
                              type="button"
                              disabled={deleteMut.isPending}
                              onClick={() => deleteMut.mutate(item.id)}
                              className="rounded-lg bg-rose-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-rose-700"
                            >
                              {t("table.confirmDelete")}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(null)}
                              className="rounded-lg border border-slate-300 px-2 py-1 text-xs text-slate-700 dark:border-slate-700 dark:text-slate-300"
                            >
                              {tc("actions.cancel")}
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            aria-label={t("table.deleteAria", { filename: item.original_filename })}
                            onClick={() => setConfirmDeleteId(item.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950/60"
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>{tc("actions.delete")}</span>
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-400">
            <span className="tabular-nums">
              {t("pagination.count", { count: total })} —{" "}
              {t("pagination.pageSummary", { page: page + 1, totalPages })}
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={page === 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-800 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                <span>{tc("actions.prev")}</span>
              </button>
              <button
                type="button"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage((p) => p + 1)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-800 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                <span>{tc("actions.next")}</span>
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
