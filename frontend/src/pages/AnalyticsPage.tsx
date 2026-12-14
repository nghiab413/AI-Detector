/** Stitch S14 Analytics Dashboard (`/analytics`): Workspace (Reviewer) & System Overview (Admin). */

import { useQuery } from "@tanstack/react-query";
import { BarChart3, Database, ShieldAlert, TrendingUp } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { fetchAdminOverviewAnalytics, fetchWorkspaceAnalytics } from "../lib/adminApi";
import { ApiError, listWorkspaces } from "../lib/apiClient";
import { useCan } from "../lib/permissions";
import { useAuth } from "../lib/useAuth";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function heightClassForRatio(ratio: number): string {
  if (ratio <= 0) return "h-1";
  if (ratio < 0.15) return "h-4";
  if (ratio < 0.3) return "h-8";
  if (ratio < 0.45) return "h-12";
  if (ratio < 0.6) return "h-16";
  if (ratio < 0.75) return "h-20";
  if (ratio < 0.9) return "h-24";
  return "h-28";
}

export function AnalyticsPage(): ReactNode {
  const { t } = useTranslation(["admin", "errors"]);
  const { user } = useAuth();
  const { activeWorkspaceId } = useCan();
  const isAdmin = user?.system_role === "admin";

  const [scope, setScope] = useState<"workspace" | "system">(isAdmin ? "system" : "workspace");
  const [selectedWsId, setSelectedWsId] = useState(activeWorkspaceId ?? "");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const workspacesQuery = useQuery({
    queryKey: ["workspaces"],
    queryFn: listWorkspaces,
  });

  useEffect(() => {
    if (activeWorkspaceId) {
      setSelectedWsId(activeWorkspaceId);
      return;
    }
    const first = workspacesQuery.data?.items[0];
    if (!selectedWsId && first) {
      setSelectedWsId(first.id);
    }
  }, [activeWorkspaceId, workspacesQuery.data, selectedWsId]);

  const wsQuery = useQuery({
    queryKey: ["analytics-workspace", selectedWsId, dateFrom, dateTo],
    queryFn: () =>
      fetchWorkspaceAnalytics(selectedWsId, {
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
      }),
    enabled: scope === "workspace" && Boolean(selectedWsId),
  });

  const adminQuery = useQuery({
    queryKey: ["analytics-admin", dateFrom, dateTo],
    queryFn: () =>
      fetchAdminOverviewAnalytics({
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
      }),
    enabled: scope === "system" && isAdmin,
  });

  const activeQuery = scope === "system" ? adminQuery : wsQuery;
  const activeData = activeQuery.data;
  const daily = activeData?.daily_series ?? [];
  const maxDayTotal = Math.max(1, ...daily.map((d) => d.total));
  const cls = activeData?.ai_classification;

  return (
    <section className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            {t("analytics.title")}
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            {t("analytics.subtitle")}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {isAdmin && (
            <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1 dark:border-slate-800 dark:bg-slate-900">
              <button
                type="button"
                onClick={() => setScope("workspace")}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                  scope === "workspace"
                    ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-white"
                    : "text-slate-600 dark:text-slate-400"
                }`}
              >
                {t("analytics.scopeWorkspace")}
              </button>
              <button
                type="button"
                onClick={() => setScope("system")}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                  scope === "system"
                    ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-white"
                    : "text-slate-600 dark:text-slate-400"
                }`}
              >
                {t("analytics.scopeSystem")}
              </button>
            </div>
          )}
        </div>
      </header>

      <div className="flex flex-wrap items-end gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        {scope === "workspace" && (
          <div>
            <label
              htmlFor="analytics-ws"
              className="block text-xs font-medium text-slate-700 dark:text-slate-300"
            >
              {t("analytics.workspaceLabel")}
            </label>
            <select
              id="analytics-ws"
              value={selectedWsId}
              onChange={(e) => setSelectedWsId(e.target.value)}
              className="mt-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
            >
              {(workspacesQuery.data?.items ?? []).map((ws) => (
                <option key={ws.id} value={ws.id}>
                  {ws.name}
                </option>
              ))}
            </select>
          </div>
        )}
        <div>
          <label
            htmlFor="analytics-from"
            className="block text-xs font-medium text-slate-700 dark:text-slate-300"
          >
            {t("analytics.dateFrom")}
          </label>
          <input
            id="analytics-from"
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            className="mt-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
        </div>
        <div>
          <label
            htmlFor="analytics-to"
            className="block text-xs font-medium text-slate-700 dark:text-slate-300"
          >
            {t("analytics.dateTo")}
          </label>
          <input
            id="analytics-to"
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            className="mt-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
        </div>
      </div>

      {activeQuery.isError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200"
        >
          {activeQuery.error instanceof ApiError
            ? activeQuery.error.message
            : t("unknown", { ns: "errors" })}
        </div>
      )}

      {activeQuery.isLoading && (
        <div role="status" className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, idx) => (
            <div
              key={idx}
              className="h-28 animate-pulse rounded-2xl border border-slate-200 bg-slate-100 dark:border-slate-800 dark:bg-slate-800/60"
            />
          ))}
        </div>
      )}

      {activeData && cls && (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-500 dark:text-slate-400">
                <BarChart3 className="h-4 w-4 text-blue-600" aria-hidden="true" />
                {t("analytics.totalDocs")}
              </div>
              <p className="mt-2 text-3xl font-bold text-slate-900 dark:text-white">
                {activeData.total_documents}
              </p>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-500 dark:text-slate-400">
                <Database className="h-4 w-4 text-indigo-600" aria-hidden="true" />
                {t("analytics.storageUsed")}
              </div>
              <p className="mt-2 text-3xl font-bold text-slate-900 dark:text-white">
                {formatBytes(activeData.storage_bytes)}
              </p>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-500 dark:text-slate-400">
                <ShieldAlert className="h-4 w-4 text-rose-600" aria-hidden="true" />
                {t("analytics.flagged")}
              </div>
              <p className="mt-2 text-3xl font-bold text-rose-600 dark:text-rose-400">
                {cls.flagged}
              </p>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-500 dark:text-slate-400">
                <TrendingUp className="h-4 w-4 text-emerald-600" aria-hidden="true" />
                {t("analytics.clean")}
              </div>
              <p className="mt-2 text-3xl font-bold text-emerald-600 dark:text-emerald-400">
                {cls.clean}
              </p>
            </div>
          </div>

          {/* Classification Breakdown + Daily Bar Chart */}
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                {t("analytics.classificationTitle")}
              </h2>
              <dl className="mt-4 space-y-3 text-sm">
                <div className="flex items-center justify-between">
                  <dt className="text-emerald-700 dark:text-emerald-400">{t("analytics.clean")}</dt>
                  <dd className="font-bold text-slate-900 dark:text-white">{cls.clean}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-amber-700 dark:text-amber-400">
                    {t("analytics.suspicious")}
                  </dt>
                  <dd className="font-bold text-slate-900 dark:text-white">{cls.suspicious}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-rose-700 dark:text-rose-400">{t("analytics.flagged")}</dt>
                  <dd className="font-bold text-slate-900 dark:text-white">{cls.flagged}</dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-slate-500 dark:text-slate-400">{t("analytics.unscored")}</dt>
                  <dd className="font-bold text-slate-900 dark:text-white">{cls.unscored}</dd>
                </div>
              </dl>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs lg:col-span-2 dark:border-slate-800 dark:bg-slate-900">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                {t("analytics.dailyTitle")}
              </h2>
              {daily.length === 0 ? (
                <p className="mt-4 text-sm text-slate-500">{t("analytics.noData")}</p>
              ) : (
                <div className="mt-4 flex h-36 items-end gap-1.5 overflow-x-auto pb-2">
                  {daily.slice(-21).map((pt) => (
                    <div
                      key={pt.date}
                      className="flex min-w-6 flex-1 flex-col items-center justify-end gap-1"
                      title={`${pt.date}: ${pt.total}`}
                    >
                      <div
                        className={`w-full rounded-t-md bg-blue-600/90 dark:bg-blue-500 ${heightClassForRatio(pt.total / maxDayTotal)}`}
                      />
                      <span className="text-[10px] text-slate-500 dark:text-slate-400">
                        {pt.date.slice(5)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Admin Queue Stats */}
          {scope === "system" && adminQuery.data && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                {t("analytics.queuesTitle")}
              </h2>
              <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
                {adminQuery.data.queues.map((q) => (
                  <div
                    key={q.queue_name}
                    className="rounded-xl border border-slate-200 p-4 text-xs dark:border-slate-800"
                  >
                    <p className="font-mono font-semibold text-slate-900 dark:text-white">
                      queue: {q.queue_name}
                    </p>
                    <p className="mt-2 text-slate-600 dark:text-slate-400">
                      queued: {q.queued} · running: {q.running} · completed: {q.completed} · failed:{" "}
                      {q.failed} ({q.failure_rate_pct}%)
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Top Tables */}
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                {scope === "system" ? t("analytics.topWorkspaces") : t("analytics.topCampaigns")}
              </h2>
              <ul className="mt-3 divide-y divide-slate-100 text-xs dark:divide-slate-800">
                {(scope === "system"
                  ? (adminQuery.data?.top_workspaces ?? [])
                  : (wsQuery.data?.top_campaigns ?? [])
                ).map((item) => (
                  <li key={item.id} className="flex items-center justify-between py-2.5">
                    <span className="font-medium text-slate-900 dark:text-white">{item.label}</span>
                    <span className="text-slate-500 dark:text-slate-400">
                      {t("analytics.submissionsCount", { count: item.submissions_count })} ·{" "}
                      {t("analytics.flaggedCount", { count: item.flagged_count })}
                    </span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                {t("analytics.topUsers")}
              </h2>
              <ul className="mt-3 divide-y divide-slate-100 text-xs dark:divide-slate-800">
                {activeData.top_users.map((item) => (
                  <li key={item.id} className="flex items-center justify-between py-2.5">
                    <span className="font-medium text-slate-900 dark:text-white">{item.label}</span>
                    <span className="text-slate-500 dark:text-slate-400">
                      {t("analytics.submissionsCount", { count: item.submissions_count })} ·{" "}
                      {t("analytics.flaggedCount", { count: item.flagged_count })}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </>
      )}
    </section>
  );
}
