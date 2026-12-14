/**
 * Stitch S09 Document Version Comparison Tab (AI score delta, signals table & accessible line diff).
 */

import { useQuery } from "@tanstack/react-query";
import { Minus, Plus, TrendingDown, TrendingUp } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, compareDocumentVersions, listDocumentVersions } from "../../lib/apiClient";

interface VersionCompareTabProps {
  documentId: string;
  workspaceId: string | null | undefined;
  currentVersionId?: string | null;
}

export function VersionCompareTab({
  documentId,
  workspaceId,
  currentVersionId,
}: VersionCompareTabProps): ReactNode {
  const { t } = useTranslation("analysis");
  const [v1Id, setV1Id] = useState<string>("");
  const [v2Id, setV2Id] = useState<string>("");

  const versionsQuery = useQuery({
    queryKey: ["documents", "versions", workspaceId, documentId],
    queryFn: () => listDocumentVersions(workspaceId ?? "", documentId),
    enabled: Boolean(workspaceId && documentId),
  });

  const validatedVersions = useMemo(
    () =>
      (versionsQuery.data?.items ?? [])
        .filter((v) => v.upload_status === "validated")
        .sort((a, b) => a.version_no - b.version_no),
    [versionsQuery.data?.items],
  );

  useEffect(() => {
    if (validatedVersions.length < 2) {
      return;
    }
    if (!v1Id || !v2Id || v1Id === v2Id) {
      const targetV2 =
        validatedVersions.find((v) => v.id === currentVersionId)?.id ??
        validatedVersions[validatedVersions.length - 1]?.id ??
        "";
      const targetV1 =
        validatedVersions.find((v) => v.id !== targetV2)?.id ??
        validatedVersions[0]?.id ??
        "";
      setV1Id(targetV1);
      setV2Id(targetV2);
    }
  }, [validatedVersions, currentVersionId, v1Id, v2Id]);

  const compareQuery = useQuery({
    queryKey: ["documents", "compare", documentId, v1Id, v2Id],
    queryFn: () => compareDocumentVersions(documentId, v1Id, v2Id),
    enabled: Boolean(documentId && v1Id && v2Id && v1Id !== v2Id),
  });

  if (versionsQuery.isLoading) {
    return (
      <div role="status" className="rounded-2xl border border-slate-200 bg-white p-5 text-sm text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
        {t("compare.loading")}
      </div>
    );
  }

  if (validatedVersions.length < 2) {
    return (
      <section aria-label={t("compare.sectionAria")} className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <h2 className="text-base font-semibold text-slate-900 dark:text-white">{t("compare.title")}</h2>
        <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">{t("compare.needTwoVersions")}</p>
      </section>
    );
  }

  const cmp = compareQuery.data;

  return (
    <section aria-label={t("compare.sectionAria")} className="space-y-4">
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <h2 className="text-base font-semibold text-slate-900 dark:text-white">{t("compare.title")}</h2>
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex flex-col gap-1 text-xs font-medium text-slate-700 dark:text-slate-300">
              <span>{t("compare.selectV1")}</span>
              <select
                value={v1Id}
                onChange={(e) => setV1Id(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              >
                {validatedVersions.map((ver) => (
                  <option key={ver.id} value={ver.id} disabled={ver.id === v2Id}>
                    v{ver.version_no} — {ver.original_filename}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs font-medium text-slate-700 dark:text-slate-300">
              <span>{t("compare.selectV2")}</span>
              <select
                value={v2Id}
                onChange={(e) => setV2Id(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              >
                {validatedVersions.map((ver) => (
                  <option key={ver.id} value={ver.id} disabled={ver.id === v1Id}>
                    v{ver.version_no} — {ver.original_filename}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>

        {compareQuery.isLoading && (
          <p role="status" className="mt-4 text-sm text-slate-600 dark:text-slate-400">
            {t("compare.loading")}
          </p>
        )}

        {compareQuery.isError && (
          <p role="alert" className="mt-4 rounded-xl bg-rose-50 px-3 py-2 text-xs text-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
            {compareQuery.error instanceof ApiError
              ? compareQuery.error.message
              : t("compare.loading")}
          </p>
        )}

        {cmp && (
          <div className="mt-5 space-y-5">
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-slate-950/60">
                <p className="text-xs text-slate-500 dark:text-slate-400">{t("compare.deltaAi")}</p>
                <div className="mt-1 flex items-center gap-2 text-lg font-bold tabular-nums text-slate-900 dark:text-white">
                  {cmp.delta_ai < 0 ? (
                    <TrendingDown className="h-5 w-5 text-emerald-600" aria-hidden="true" />
                  ) : (
                    <TrendingUp className="h-5 w-5 text-amber-600" aria-hidden="true" />
                  )}
                  <span>{cmp.delta_ai > 0 ? `+${cmp.delta_ai.toFixed(1)}%` : `${cmp.delta_ai.toFixed(1)}%`}</span>
                </div>
                <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                  {t("compare.v1Label", { no: cmp.v1.version_no, runNo: cmp.v1.run_no })}:{" "}
                  {cmp.v1.ai_probability ?? "—"}% →{" "}
                  {t("compare.v2Label", { no: cmp.v2.version_no, runNo: cmp.v2.run_no })}:{" "}
                  {cmp.v2.ai_probability ?? "—"}%
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-slate-950/60">
                <p className="text-xs text-slate-500 dark:text-slate-400">{t("compare.deltaSpans")}</p>
                <p className="mt-1 text-lg font-bold tabular-nums text-slate-900 dark:text-white">
                  {cmp.delta_spans > 0 ? `+${cmp.delta_spans}` : cmp.delta_spans}
                </p>
                <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                  {cmp.suspicious_spans_v1} → {cmp.suspicious_spans_v2}
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-slate-950/60">
                {typeof cmp.similarity_v1 === "number" &&
                typeof cmp.similarity_v2 === "number" &&
                typeof cmp.delta_similarity === "number" ? (
                  <>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {t("compare.similarityLabel")}
                    </p>
                    <div className="mt-1 flex items-center gap-2 text-lg font-bold tabular-nums text-slate-900 dark:text-white">
                      {cmp.delta_similarity < 0 ? (
                        <TrendingDown className="h-5 w-5 text-emerald-600" aria-hidden="true" />
                      ) : (
                        <TrendingUp className="h-5 w-5 text-amber-600" aria-hidden="true" />
                      )}
                      <span>
                        {cmp.delta_similarity > 0
                          ? `+${cmp.delta_similarity.toFixed(1)}%`
                          : `${cmp.delta_similarity.toFixed(1)}%`}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                      {t("compare.similarityValues", {
                        v1: cmp.similarity_v1.toFixed(1),
                        v2: cmp.similarity_v2.toFixed(1),
                      })}
                    </p>
                  </>
                ) : (
                  <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                    {t("compare.similarityPending")}
                  </p>
                )}
              </div>
            </div>

            {(cmp.resolved_quotes.length > 0 || cmp.new_quotes.length > 0) && (
              <div className="grid gap-3 md:grid-cols-2">
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/40 p-3 dark:border-emerald-900/50 dark:bg-emerald-950/20">
                  <h3 className="text-xs font-semibold text-emerald-900 dark:text-emerald-200">
                    {t("compare.resolvedTitle", { count: cmp.resolved_quotes.length })}
                  </h3>
                  <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-slate-700 dark:text-slate-300">
                    {cmp.resolved_quotes.map((q, idx) => (
                      <li key={idx}>“{q}”</li>
                    ))}
                  </ul>
                </div>
                <div className="rounded-xl border border-rose-200 bg-rose-50/40 p-3 dark:border-rose-900/50 dark:bg-rose-950/20">
                  <h3 className="text-xs font-semibold text-rose-900 dark:text-rose-200">
                    {t("compare.newTitle", { count: cmp.new_quotes.length })}
                  </h3>
                  <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-slate-700 dark:text-slate-300">
                    {cmp.new_quotes.map((q, idx) => (
                      <li key={idx}>“{q}”</li>
                    ))}
                  </ul>
                </div>
              </div>
            )}

            {cmp.signals_diff.length > 0 && (
              <div>
                <h3 className="mb-2 text-xs font-semibold text-slate-800 dark:text-slate-200">
                  {t("compare.signalsTitle")}
                </h3>
                <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-slate-600 dark:bg-slate-950 dark:text-slate-400">
                      <tr>
                        <th className="px-3 py-2 font-medium">{t("compare.signalNameCol")}</th>
                        <th className="px-3 py-2 font-medium">{t("compare.signalV1Col")}</th>
                        <th className="px-3 py-2 font-medium">{t("compare.signalV2Col")}</th>
                        <th className="px-3 py-2 font-medium">{t("compare.signalDeltaCol")}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                      {cmp.signals_diff.map((row) => (
                        <tr key={row.signal_name}>
                          <td className="px-3 py-2 font-medium text-slate-900 dark:text-white">
                            {row.display_name}
                          </td>
                          <td className="px-3 py-2 font-mono tabular-nums text-slate-700 dark:text-slate-300">
                            {row.score_v1 !== null && row.score_v1 !== undefined
                              ? row.score_v1.toFixed(2)
                              : "—"}
                          </td>
                          <td className="px-3 py-2 font-mono tabular-nums text-slate-700 dark:text-slate-300">
                            {row.score_v2 !== null && row.score_v2 !== undefined
                              ? row.score_v2.toFixed(2)
                              : "—"}
                          </td>
                          <td className="px-3 py-2 font-mono tabular-nums text-slate-800 dark:text-slate-200">
                            {row.delta !== null && row.delta !== undefined
                              ? row.delta > 0
                                ? `+${row.delta.toFixed(2)}`
                                : row.delta.toFixed(2)
                              : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            <div>
              <h3 className="mb-2 text-xs font-semibold text-slate-800 dark:text-slate-200">
                {t("compare.diffTitle")}
              </h3>
              {cmp.diff_lines.length === 0 ? (
                <p className="text-xs text-slate-600 dark:text-slate-400">{t("compare.diffEmpty")}</p>
              ) : (
                <div className="max-h-72 overflow-y-auto rounded-xl border border-slate-200 font-mono text-xs dark:border-slate-800">
                  {cmp.diff_lines.map((line, idx) => (
                    <div
                      key={idx}
                      className={`flex items-start gap-2 px-3 py-1 ${
                        line.kind === "add"
                          ? "bg-emerald-50 text-emerald-950 dark:bg-emerald-950/35 dark:text-emerald-200"
                          : line.kind === "remove"
                            ? "bg-rose-50 text-rose-950 dark:bg-rose-950/35 dark:text-rose-200"
                            : "bg-white text-slate-700 dark:bg-slate-900 dark:text-slate-300"
                      }`}
                    >
                      <span className="mt-0.5 shrink-0 font-bold" aria-hidden="true">
                        {line.kind === "add" ? (
                          <Plus className="h-3.5 w-3.5 text-emerald-700 dark:text-emerald-400" />
                        ) : line.kind === "remove" ? (
                          <Minus className="h-3.5 w-3.5 text-rose-700 dark:text-rose-400" />
                        ) : (
                          <span className="inline-block w-3.5 text-center text-slate-400">·</span>
                        )}
                      </span>
                      {line.kind !== "equal" && (
                        <span className="sr-only">
                          {line.kind === "add" ? t("compare.addedBadge") : t("compare.removedBadge")}
                        </span>
                      )}
                      <span className="whitespace-pre-wrap break-words">{line.text}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
