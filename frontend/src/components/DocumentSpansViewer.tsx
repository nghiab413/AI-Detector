/** Document suspicious spans viewer allowing users to inspect flagged sections and reasons. */

import { AlertTriangle, CheckCircle2, FileText, MessageSquarePlus, ShieldAlert } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import type { SuspiciousSpan } from "../schemas/api";
import type { TextOffsetAnchor } from "../schemas/review";

export interface DocumentSpansViewerProps {
  spans: SuspiciousSpan[];
  documentText?: string;
  onAnnotateSpan?: (anchor: TextOffsetAnchor) => void;
}

export function DocumentSpansViewer({
  spans,
  documentText,
  onAnnotateSpan,
}: DocumentSpansViewerProps): ReactNode {
  const { t } = useTranslation(["analysis", "review"]);
  const [selectedIndex, setSelectedIndex] = useState<number>(0);

  const selected = spans[selectedIndex] ?? null;

  const getSeverityMeta = (severity: SuspiciousSpan["severity"]): {
    label: string;
    badgeCls: string;
    highlightCls: string;
    Icon: typeof ShieldAlert;
  } => {
    if (severity === "high") {
      return {
        label: t("spans.severity.high"),
        badgeCls: "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200",
        highlightCls: "bg-rose-200/80 text-rose-950 dark:bg-rose-900/70 dark:text-rose-100",
        Icon: ShieldAlert,
      };
    }
    if (severity === "medium") {
      return {
        label: t("spans.severity.medium"),
        badgeCls: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200",
        highlightCls: "bg-amber-200/80 text-amber-950 dark:bg-amber-900/70 dark:text-amber-100",
        Icon: AlertTriangle,
      };
    }
    return {
      label: t("spans.severity.low"),
      badgeCls: "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200",
      highlightCls: "bg-sky-200/80 text-sky-950 dark:bg-sky-900/70 dark:text-sky-100",
      Icon: CheckCircle2,
    };
  };

  return (
    <section
      aria-label={t("spans.sectionAria")}
      className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="mb-4 flex items-center gap-2">
        <FileText className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
        <h3 className="text-base font-semibold text-slate-900 dark:text-white">
          {t("spans.title", { count: spans.length })}
        </h3>
      </div>

      {spans.length === 0 ? (
        <p className="rounded-xl border border-dashed border-slate-300 p-4 text-sm text-slate-600 dark:border-slate-700 dark:text-slate-400">
          {t("spans.empty")}
        </p>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="space-y-2" role="list" aria-label={t("spans.listAria")}>
            {spans.map((span, idx) => {
              const meta = getSeverityMeta(span.severity);
              const Icon = meta.Icon;
              const isSelected = idx === selectedIndex;
              const excerpt =
                span.quote && span.quote.trim().length > 0
                  ? span.quote
                  : documentText && span.end > span.start
                    ? documentText.slice(span.start, Math.min(span.end, span.start + 180))
                    : null;

              return (
                <button
                  key={`${span.start}-${span.end}-${idx}`}
                  type="button"
                  aria-pressed={isSelected}
                  onClick={() => setSelectedIndex(idx)}
                  className={`w-full rounded-xl border p-3 text-left transition ${
                    isSelected
                      ? "border-indigo-500 bg-indigo-50/70 dark:border-indigo-400 dark:bg-indigo-950/50"
                      : "border-slate-200 bg-slate-50/60 hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-950/60 dark:hover:bg-slate-800/70"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${meta.badgeCls}`}
                    >
                      <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{meta.label}</span>
                    </span>
                    <span className="font-mono text-xs text-slate-500 dark:text-slate-400">
                      {t("spans.charRange", { start: span.start, end: span.end })}
                    </span>
                  </div>
                  {excerpt ? (
                    <p className={`mt-2 rounded px-2 py-1 text-xs leading-relaxed ${meta.highlightCls}`}>
                      “{excerpt}”
                    </p>
                  ) : (
                    <p className="mt-2 line-clamp-2 text-sm text-slate-700 dark:text-slate-300">
                      {span.reason}
                    </p>
                  )}
                </button>
              );
            })}
          </div>

          {selected && (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-sm font-semibold text-slate-900 dark:text-white">
                  {t("spans.flagReasonTitle", { index: selectedIndex + 1 })}
                </h4>
                {onAnnotateSpan && selected.end > selected.start && (
                  <button
                    type="button"
                    onClick={() =>
                      onAnnotateSpan({
                        start: selected.start,
                        end: selected.end,
                        quote: selected.quote ?? null,
                      })
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-white px-2.5 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-800 dark:bg-slate-900 dark:text-indigo-300"
                  >
                    <MessageSquarePlus className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{t("review:notes.annotateSpanBtn")}</span>
                  </button>
                )}
              </div>
              <p className="mt-1 font-mono text-xs text-slate-500 dark:text-slate-400">
                {t("spans.charPosition", { start: selected.start, end: selected.end })}
              </p>
              <p className="mt-3 text-sm leading-relaxed text-slate-800 dark:text-slate-200">
                {selected.reason}
              </p>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
