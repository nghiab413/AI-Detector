/** Stitch S14 Immutable Audit Log Viewer (`/admin/audit`): Filters, Before/After Diff & Hash-Chain Verify. */

import { useMutation, useQuery } from "@tanstack/react-query";
import { CheckCircle2, Download, ShieldAlert, ShieldCheck } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { fetchAdminAuditLogs, verifyAdminAuditChain } from "../lib/adminApi";

export function AdminAuditPage(): ReactNode {
  const { t } = useTranslation("admin");

  const [eventFilter, setEventFilter] = useState("");
  const [outcomeFilter, setOutcomeFilter] = useState("");
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const logsQuery = useQuery({
    queryKey: ["admin-audit-logs", eventFilter, outcomeFilter],
    queryFn: () =>
      fetchAdminAuditLogs({
        event_type: eventFilter.trim() || undefined,
        outcome: outcomeFilter || undefined,
        limit: 50,
      }),
  });

  const verifyMut = useMutation({
    mutationFn: verifyAdminAuditChain,
  });

  return (
    <section className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            {t("audit.title")}
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{t("audit.subtitle")}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => verifyMut.mutate()}
            disabled={verifyMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
          >
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            {t("audit.verifyChain")}
          </button>
          <a
            href="/api/v1/admin/audit-logs/export"
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
          >
            <Download className="h-4 w-4" aria-hidden="true" />
            {t("audit.exportCsv")}
          </a>
        </div>
      </header>

      {verifyMut.data && (
        <div
          role="status"
          className={`flex items-center gap-2 rounded-xl border p-4 text-sm font-medium ${
            verifyMut.data.valid
              ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-300"
              : "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/30 dark:text-rose-300"
          }`}
        >
          {verifyMut.data.valid ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          ) : (
            <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
          )}
          <span>
            {verifyMut.data.valid
              ? t("audit.chainValid", { count: verifyMut.data.checked_count })
              : t("audit.chainBroken")}
          </span>
        </div>
      )}

      <div className="flex flex-wrap gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <input
          type="search"
          aria-label={t("audit.filterEvent")}
          placeholder={t("audit.filterEvent")}
          value={eventFilter}
          onChange={(e) => setEventFilter(e.target.value)}
          className="min-w-64 flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
        />
        <select
          aria-label={t("audit.outcomeCol")}
          value={outcomeFilter}
          onChange={(e) => setOutcomeFilter(e.target.value)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
        >
          <option value="">{t("audit.outcomeAll")}</option>
          <option value="success">{t("audit.outcomeSuccess")}</option>
          <option value="failure">{t("audit.outcomeFailure")}</option>
          <option value="blocked">{t("audit.outcomeBlocked")}</option>
        </select>
      </div>

      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900">
        {!logsQuery.data?.items.length ? (
          <p className="p-6 text-sm text-slate-500 dark:text-slate-400">{t("audit.empty")}</p>
        ) : (
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800 dark:text-slate-400">
                <th className="px-4 py-3 font-semibold">{t("audit.timeCol")}</th>
                <th className="px-4 py-3 font-semibold">{t("audit.eventCol")}</th>
                <th className="px-4 py-3 font-semibold">{t("audit.resourceCol")}</th>
                <th className="px-4 py-3 font-semibold">{t("audit.outcomeCol")}</th>
                <th className="px-4 py-3 text-right font-semibold">{t("audit.diffCol")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {logsQuery.data.items.map((row) => (
                <tr key={row.id}>
                  <td className="px-4 py-3 whitespace-nowrap text-slate-500 dark:text-slate-400">
                    {new Date(row.created_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-3 font-mono font-semibold text-slate-900 dark:text-white">
                    {row.event_type}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-600 dark:text-slate-300">
                    {row.resource_type ?? "-"}
                  </td>
                  <td className="px-4 py-3">
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                      {row.outcome}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-right">
                    {(row.before_json || row.after_json) && (
                      <button
                        type="button"
                        onClick={() => setExpandedId(expandedId === row.id ? null : row.id)}
                        className="rounded-lg border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200"
                      >
                        {expandedId === row.id ? t("audit.hideDiff") : t("audit.viewDiff")}
                      </button>
                    )}
                    {expandedId === row.id && (
                      <div className="mt-2 grid grid-cols-1 gap-2 text-left sm:grid-cols-2">
                        <pre className="overflow-x-auto rounded-lg bg-slate-100 p-2 font-mono text-[11px] dark:bg-slate-950">
                          {t("audit.beforeLabel")}: {JSON.stringify(row.before_json ?? {}, null, 2)}
                        </pre>
                        <pre className="overflow-x-auto rounded-lg bg-slate-100 p-2 font-mono text-[11px] dark:bg-slate-950">
                          {t("audit.afterLabel")}: {JSON.stringify(row.after_json ?? {}, null, 2)}
                        </pre>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
