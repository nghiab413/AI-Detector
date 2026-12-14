/** Expandable list of detection signals with SVG progress bar (zero inline CSS styles). */

import { ChevronDown, ChevronUp, Info } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { formatAxis } from "../i18n/vi";
import type { SignalOut } from "../schemas/api";

function barColorClass(value: number | null, status: SignalOut["status"]): string {
  if (status !== "ok" || value === null) return "fill-slate-400 dark:fill-slate-600";
  if (value >= 0.7) return "fill-rose-600 dark:fill-rose-400";
  if (value >= 0.35) return "fill-amber-500 dark:fill-amber-400";
  return "fill-emerald-600 dark:fill-emerald-400";
}

export function SignalList({ signals }: { signals: SignalOut[] }): ReactNode {
  const { t } = useTranslation("analysis");
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  if (signals.length === 0) {
    return (
      <p className="rounded-xl border border-dashed border-slate-300 p-4 text-sm text-slate-600 dark:border-slate-700 dark:text-slate-400">
        {t("signals.empty")}
      </p>
    );
  }

  const getStatusBadge = (status: SignalOut["status"]): { label: string; cls: string } => {
    switch (status) {
      case "ok":
        return {
          label: t("signals.status.ok"),
          cls: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
        };
      case "n/a":
        return {
          label: t("signals.status.na"),
          cls: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400",
        };
      case "error":
        return {
          label: t("signals.status.error"),
          cls: "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-200",
        };
    }
  };

  const toggle = (name: string): void => {
    setExpanded((prev) => ({ ...prev, [name]: !prev[name] }));
  };

  return (
    <ul className="space-y-3" aria-label={t("signals.listAria")}>
      {signals.map((sig) => {
        const isOpen = Boolean(expanded[sig.signal_name]);
        const pct = sig.value === null ? 0 : Math.round(Math.min(1, Math.max(0, sig.value)) * 100);
        const badge = getStatusBadge(sig.status);
        const detailEntries = Object.entries(sig.details);

        return (
          <li
            key={sig.signal_name}
            className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900"
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h4 className="text-sm font-semibold text-slate-900 dark:text-white">
                    {sig.display_name}
                  </h4>
                  <span className="rounded-md bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200">
                    {formatAxis(sig.target_axis)}
                  </span>
                  <span className={`rounded-md px-2 py-0.5 text-xs font-medium ${badge.cls}`}>
                    {badge.label}
                  </span>
                </div>
                <p className="mt-1.5 text-sm text-slate-700 dark:text-slate-300">{sig.evidence}</p>
              </div>

              <div className="flex shrink-0 flex-col items-end gap-1">
                <span className="text-sm font-bold tabular-nums text-slate-900 dark:text-white">
                  {sig.value === null ? "N/A" : `${pct}%`}
                </span>
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  {t("signals.weightLabel", { percent: Math.round(sig.effective_weight * 100) })}
                </span>
              </div>
            </div>

            <div
              role="meter"
              aria-label={t("signals.meterAria", { name: sig.display_name })}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={pct}
              className="mt-3"
            >
              <svg
                viewBox="0 0 100 6"
                preserveAspectRatio="none"
                className="h-2 w-full overflow-hidden rounded-full"
                aria-hidden="true"
              >
                <rect
                  x="0"
                  y="0"
                  width="100"
                  height="6"
                  rx="3"
                  className="fill-slate-200 dark:fill-slate-800"
                />
                {sig.value !== null && sig.status === "ok" && (
                  <rect
                    x="0"
                    y="0"
                    width={pct}
                    height="6"
                    rx="3"
                    className={barColorClass(sig.value, sig.status)}
                  />
                )}
              </svg>
            </div>

            <div className="mt-3 flex items-center justify-between">
              <button
                type="button"
                aria-expanded={isOpen}
                onClick={() => toggle(sig.signal_name)}
                className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-700 hover:text-indigo-900 dark:text-indigo-300 dark:hover:text-indigo-100"
              >
                <Info className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{isOpen ? t("signals.hideDetails") : t("signals.showDetails")}</span>
                {isOpen ? (
                  <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                )}
              </button>
              <span className="font-mono text-xs text-slate-500 dark:text-slate-400">
                {sig.signal_name}
              </span>
            </div>

            {isOpen && (
              <div className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-700 dark:bg-slate-950 dark:text-slate-300">
                <div className="mb-2 flex flex-wrap gap-4">
                  <span>
                    {t("signals.rawWeight")} <strong>{(sig.weight * 100).toFixed(1)}%</strong>
                  </span>
                  <span>
                    {t("signals.effectiveWeight")} <strong>{(sig.effective_weight * 100).toFixed(1)}%</strong>
                  </span>
                </div>
                {detailEntries.length > 0 ? (
                  <dl className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                    {detailEntries.map(([key, val]) => (
                      <div key={key} className="flex items-baseline justify-between gap-2 border-b border-slate-200/70 pb-1 dark:border-slate-800">
                        <dt className="font-mono text-slate-600 dark:text-slate-400">{key}</dt>
                        <dd className="truncate font-medium text-slate-900 dark:text-slate-100">
                          {typeof val === "object" && val !== null ? JSON.stringify(val) : String(val)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                ) : (
                  <p className="text-slate-500 dark:text-slate-400">{t("signals.noExtraDetails")}</p>
                )}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
