/**
 * Accessible SVG radial gauge for % AI probability.
 * Uses color + text label + icon (never color alone) and zero inline CSS styles (CSP-safe).
 */

import { AlertTriangle, CheckCircle2, ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

export interface ProbabilityGaugeProps {
  label: string;
  value: number | null;
  subtitle?: string;
}

const RADIUS = 46;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

export function classifyLevel(value: number): "low" | "medium" | "high" {
  if (value >= 70) return "high";
  if (value >= 35) return "medium";
  return "low";
}

function formatPercent(value: number): string {
  return Number.isInteger(value) ? `${value}%` : `${value.toFixed(1)}%`;
}

export function ProbabilityGauge({ label, value, subtitle }: ProbabilityGaugeProps): ReactNode {
  const { t } = useTranslation("analysis");
  const clamped = value === null ? 0 : Math.min(100, Math.max(0, value));
  const level = classifyLevel(clamped);
  const dashOffset = CIRCUMFERENCE * (1 - clamped / 100);

  const levelMeta =
    level === "high"
      ? {
          text: t("gauge.level.high"),
          strokeClass: "stroke-rose-600 dark:stroke-rose-400",
          badgeClass:
            "bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/70 dark:text-rose-200 dark:border-rose-800",
          Icon: ShieldAlert,
        }
      : level === "medium"
        ? {
            text: t("gauge.level.medium"),
            strokeClass: "stroke-amber-600 dark:stroke-amber-400",
            badgeClass:
              "bg-amber-100 text-amber-900 border-amber-200 dark:bg-amber-950/70 dark:text-amber-200 dark:border-amber-800",
            Icon: AlertTriangle,
          }
        : {
            text: t("gauge.level.low"),
            strokeClass: "stroke-emerald-600 dark:stroke-emerald-400",
            badgeClass:
              "bg-emerald-100 text-emerald-900 border-emerald-200 dark:bg-emerald-950/70 dark:text-emerald-200 dark:border-emerald-800",
            Icon: CheckCircle2,
          };

  const LevelIcon = levelMeta.Icon;

  return (
    <div className="flex flex-col items-center rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
      <h3 className="text-center text-sm font-semibold text-slate-800 dark:text-slate-100">
        {label}
      </h3>

      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(clamped)}
        aria-valuetext={value === null ? t("gauge.noData") : `${formatPercent(clamped)} (${levelMeta.text})`}
        className="relative my-3 flex h-36 w-36 items-center justify-center"
      >
        <svg viewBox="0 0 120 120" className="h-36 w-36 -rotate-90" aria-hidden="true">
          <circle
            cx="60"
            cy="60"
            r={RADIUS}
            fill="none"
            strokeWidth="10"
            className="stroke-slate-200 dark:stroke-slate-800"
          />
          <circle
            cx="60"
            cy="60"
            r={RADIUS}
            fill="none"
            strokeWidth="10"
            strokeLinecap="round"
            strokeDasharray={CIRCUMFERENCE.toFixed(2)}
            strokeDashoffset={dashOffset.toFixed(2)}
            className={levelMeta.strokeClass}
          />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className="text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
            {value === null ? "—" : formatPercent(clamped)}
          </span>
        </div>
      </div>

      <span
        className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${levelMeta.badgeClass}`}
      >
        <LevelIcon className="h-3.5 w-3.5" aria-hidden="true" />
        <span>{value === null ? t("gauge.unavailableBadge") : levelMeta.text}</span>
      </span>

      {subtitle && (
        <p className="mt-2 text-center text-xs text-slate-600 dark:text-slate-400">{subtitle}</p>
      )}
    </div>
  );
}
