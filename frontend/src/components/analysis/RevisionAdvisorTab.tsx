/**
 * Stitch S09 Ethical Revision Advisor Tab: originality & transparency checklists.
 */

import { useQuery } from "@tanstack/react-query";
import { CheckSquare, ShieldCheck, Sparkles, Square } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, getRevisionSuggestions } from "../../lib/apiClient";

interface RevisionAdvisorTabProps {
  analysisId: string;
}

export function RevisionAdvisorTab({ analysisId }: RevisionAdvisorTabProps): ReactNode {
  const { t } = useTranslation("analysis");
  const [checkedMap, setCheckedMap] = useState<Record<string, boolean>>({});

  const advisorQuery = useQuery({
    queryKey: ["analysis", analysisId, "revision-suggestions"],
    queryFn: () => getRevisionSuggestions(analysisId),
    enabled: Boolean(analysisId),
  });

  if (advisorQuery.isLoading) {
    return (
      <div
        role="status"
        aria-label={t("advisor.loading")}
        className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400"
      >
        {t("advisor.loading")}
      </div>
    );
  }

  if (advisorQuery.isError) {
    const msg =
      advisorQuery.error instanceof ApiError
        ? advisorQuery.error.message
        : t("advisor.empty");
    return (
      <div role="alert" className="rounded-2xl border border-rose-200 bg-white p-5 text-sm text-rose-800 dark:border-rose-900 dark:bg-slate-900 dark:text-rose-200">
        {msg}
      </div>
    );
  }

  const data = advisorQuery.data;
  if (!data) {
    return null;
  }

  return (
    <section aria-label={t("advisor.sectionAria")} className="space-y-4">
      <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-4 dark:border-emerald-900/60 dark:bg-emerald-950/30">
        <div className="flex items-start gap-3">
          <ShieldCheck
            className="mt-0.5 h-5 w-5 shrink-0 text-emerald-700 dark:text-emerald-400"
            aria-hidden="true"
          />
          <div>
            <h2 className="text-sm font-semibold text-emerald-950 dark:text-emerald-100">
              {t("advisor.title")}
            </h2>
            <p className="mt-1 text-xs leading-relaxed text-emerald-900 dark:text-emerald-200">
              {data.ethical_notice}
            </p>
          </div>
        </div>
      </div>

      {data.items.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 text-sm text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
          {t("advisor.empty")}
        </div>
      ) : (
        <div className="space-y-4">
          {data.items.map((item) => (
            <article
              key={item.id}
              className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold uppercase tracking-wide text-indigo-700 dark:text-indigo-400">
                  {item.span_quote ? t("advisor.spanQuoteLabel") : t("advisor.wholeDocLabel")}
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                    item.is_fallback
                      ? "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                      : "bg-indigo-100 text-indigo-900 dark:bg-indigo-950 dark:text-indigo-200"
                  }`}
                >
                  <Sparkles className="h-3 w-3" aria-hidden="true" />
                  <span>{item.is_fallback ? t("advisor.fallbackBadge") : t("advisor.llmBadge")}</span>
                </span>
              </div>

              {item.span_quote && (
                <blockquote className="mt-2 rounded-xl border-l-4 border-amber-400 bg-amber-50/70 px-3 py-2 text-xs italic text-slate-800 dark:border-amber-500 dark:bg-amber-950/30 dark:text-slate-200">
                  “{item.span_quote}”
                </blockquote>
              )}

              <p className="mt-3 text-sm leading-relaxed text-slate-800 dark:text-slate-200">
                {item.explanation}
              </p>

              <div className="mt-4 space-y-2">
                <h3 className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                  {t("advisor.suggestionsTitle")}
                </h3>
                <ul className="space-y-1.5">
                  {item.suggestions.map((step, idx) => {
                    const key = `${item.id}:${idx}`;
                    const checked = Boolean(checkedMap[key]);
                    return (
                      <li key={key}>
                        <button
                          type="button"
                          role="checkbox"
                          aria-checked={checked}
                          onClick={() =>
                            setCheckedMap((prev) => ({ ...prev, [key]: !prev[key] }))
                          }
                          className={`flex w-full items-start gap-2.5 rounded-xl border px-3 py-2 text-left text-xs transition ${
                            checked
                              ? "border-emerald-200 bg-emerald-50/50 text-slate-500 line-through dark:border-emerald-900 dark:bg-emerald-950/20 dark:text-slate-400"
                              : "border-slate-200 bg-slate-50/70 text-slate-800 hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-950/70 dark:text-slate-200 dark:hover:bg-slate-800"
                          }`}
                        >
                          {checked ? (
                            <CheckSquare className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
                          ) : (
                            <Square className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
                          )}
                          <span>{step}</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </div>

              {item.self_check_questions.length > 0 && (
                <div className="mt-4 rounded-xl bg-slate-50 p-3 dark:bg-slate-950">
                  <h3 className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                    {t("advisor.selfCheckTitle")}
                  </h3>
                  <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-slate-700 dark:text-slate-300">
                    {item.self_check_questions.map((q, qIdx) => (
                      <li key={qIdx}>{q}</li>
                    ))}
                  </ul>
                </div>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
