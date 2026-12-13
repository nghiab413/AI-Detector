/**
 * False-Positive Guard card alerting reviewers and authors to contextual caveats
 * that can elevate false-positive AI detection rates (short text, stripped EXIF,
 * conflicting signals, low confidence, or formal academic phrasing).
 */

import { AlertTriangle, CheckCircle2, ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { FalsePositiveGuard, FalsePositiveRiskLevel } from "../schemas/api";

function riskBadgeStyle(level: FalsePositiveRiskLevel): string {
  switch (level) {
    case "high":
      return "border-rose-200 bg-rose-50 text-rose-900 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200";
    case "medium":
      return "border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-200";
    case "low":
      return "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-200";
  }
}

function factorSeverityStyle(level: FalsePositiveRiskLevel): string {
  if (level === "high") {
    return "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200";
  }
  if (level === "medium") {
    return "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200";
  }
  return "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
}

export function FalsePositiveGuardCard({
  guard,
}: {
  guard: FalsePositiveGuard | null | undefined;
}): ReactNode {
  const { t } = useTranslation("analysis");
  if (!guard) {
    return null;
  }

  return (
    <section
      aria-label={t("fpGuard.sectionAria")}
      className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-center gap-2">
          <ShieldAlert className="h-5 w-5 text-amber-600 dark:text-amber-400" aria-hidden="true" />
          <div>
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              {t("fpGuard.title")}
            </h2>
            <p className="text-xs text-slate-600 dark:text-slate-400">{t("fpGuard.subtitle")}</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${riskBadgeStyle(guard.risk_level)}`}
          >
            {guard.risk_level === "low" ? (
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>{t(`fpGuard.risk.${guard.risk_level}`)}</span>
          </span>

          {guard.review_recommended && (
            <span className="inline-flex items-center rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-900 dark:border-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-200">
              {t("fpGuard.reviewRecommended")}
            </span>
          )}
        </div>
      </div>

      {guard.factors.length === 0 ? (
        <p className="mt-4 rounded-xl border border-emerald-200/80 bg-emerald-50/50 px-4 py-3 text-xs leading-relaxed text-emerald-950 dark:border-emerald-900/70 dark:bg-emerald-950/30 dark:text-emerald-200">
          {t("fpGuard.noFactors")}
        </p>
      ) : (
        <ul className="mt-4 space-y-2.5">
          {guard.factors.map((factor) => (
            <li
              key={factor.code}
              className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-slate-950/60"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-slate-900 dark:text-white">
                    {t(`fpGuard.factors.${factor.code}.title`)}
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs font-semibold ${factorSeverityStyle(factor.severity)}`}
                  >
                    {t(`priority.${factor.severity}`)}
                  </span>
                </div>
                {factor.metric && (
                  <span className="rounded border border-slate-200 bg-white px-2 py-0.5 font-mono text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
                    {factor.metric}
                  </span>
                )}
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                {t(`fpGuard.factors.${factor.code}.desc`)}
              </p>
              <p className="mt-1 text-xs font-medium text-indigo-700 dark:text-indigo-300">
                {t(`fpGuard.factors.${factor.code}.tip`)}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
