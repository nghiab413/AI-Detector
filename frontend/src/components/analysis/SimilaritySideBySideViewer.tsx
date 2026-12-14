/**
 * Stitch S10 Side-by-Side Synchronized Similarity Viewer:
 * Highlighted overlap spans on current submission & matched source with privacy shield & sync scroll.
 */

import { ArrowLeftRight, ShieldAlert, X } from "lucide-react";
import { type ReactNode, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { MatchedSpanOut } from "../../schemas/api";

interface TextSegment {
  text: string;
  spanIndex: number | null;
}

function buildTextSegments(
  fullText: string,
  ranges: Array<{ idx: number; start: number; end: number }>,
): TextSegment[] {
  if (!fullText) return [];
  const valid = ranges
    .filter((r) => r.end > r.start && r.start < fullText.length)
    .map((r) => ({
      idx: r.idx,
      start: Math.max(0, r.start),
      end: Math.min(fullText.length, r.end),
    }))
    .sort((a, b) => a.start - b.start);

  const segments: TextSegment[] = [];
  let cursor = 0;
  for (const r of valid) {
    if (r.start < cursor) {
      if (r.end <= cursor) continue;
      segments.push({ text: fullText.slice(cursor, r.end), spanIndex: r.idx });
      cursor = r.end;
      continue;
    }
    if (r.start > cursor) {
      segments.push({ text: fullText.slice(cursor, r.start), spanIndex: null });
    }
    segments.push({ text: fullText.slice(r.start, r.end), spanIndex: r.idx });
    cursor = r.end;
  }
  if (cursor < fullText.length) {
    segments.push({ text: fullText.slice(cursor), spanIndex: null });
  }
  return segments;
}

export interface SimilaritySideBySideViewerProps {
  matchLabel: string;
  isMasked: boolean;
  acceptedCitation: boolean;
  sourceText: string;
  targetText?: string;
  spans: MatchedSpanOut[];
  onClose: () => void;
}

export function SimilaritySideBySideViewer({
  matchLabel,
  isMasked,
  acceptedCitation,
  sourceText,
  targetText = "",
  spans,
  onClose,
}: SimilaritySideBySideViewerProps): ReactNode {
  const { t } = useTranslation("analysis");
  const [syncScroll, setSyncScroll] = useState(true);
  const [activeSpanIdx, setActiveSpanIdx] = useState<number>(0);

  const leftPaneRef = useRef<HTMLDivElement | null>(null);
  const rightPaneRef = useRef<HTMLDivElement | null>(null);
  const syncingRef = useRef(false);

  const leftSegments = useMemo(
    () =>
      buildTextSegments(
        sourceText,
        spans.map((sp, idx) => ({ idx, start: sp.source_start, end: sp.source_end })),
      ),
    [sourceText, spans],
  );

  const rightSegments = useMemo(() => {
    if (isMasked || !targetText) return [];
    const targetRanges = spans
      .map((sp, idx) =>
        sp.target_start !== null &&
        sp.target_start !== undefined &&
        sp.target_end !== null &&
        sp.target_end !== undefined
          ? { idx, start: sp.target_start, end: sp.target_end }
          : null,
      )
      .filter((item): item is { idx: number; start: number; end: number } => item !== null);
    return buildTextSegments(targetText, targetRanges);
  }, [isMasked, targetText, spans]);

  const handlePaneScroll = (origin: "left" | "right"): void => {
    if (!syncScroll || syncingRef.current) return;
    const srcEl = origin === "left" ? leftPaneRef.current : rightPaneRef.current;
    const dstEl = origin === "left" ? rightPaneRef.current : leftPaneRef.current;
    if (!srcEl || !dstEl) return;
    const maxSrc = Math.max(1, srcEl.scrollHeight - srcEl.clientHeight);
    const maxDst = Math.max(1, dstEl.scrollHeight - dstEl.clientHeight);
    syncingRef.current = true;
    dstEl.scrollTop = (srcEl.scrollTop / maxSrc) * maxDst;
    queueMicrotask(() => {
      syncingRef.current = false;
    });
  };

  const jumpToSpan = (idx: number): void => {
    setActiveSpanIdx(idx);
    const leftMark = leftPaneRef.current?.querySelector(`[data-span-idx="${idx}"]`);
    const rightMark = rightPaneRef.current?.querySelector(`[data-span-idx="${idx}"]`);
    if (leftMark && typeof (leftMark as HTMLElement).scrollIntoView === "function") {
      (leftMark as HTMLElement).scrollIntoView({ behavior: "smooth", block: "center" });
    }
    if (rightMark && typeof (rightMark as HTMLElement).scrollIntoView === "function") {
      (rightMark as HTMLElement).scrollIntoView({ behavior: "smooth", block: "center" });
    }
  };

  const markBaseClass = acceptedCitation
    ? "rounded bg-emerald-200 px-0.5 text-emerald-950 dark:bg-emerald-900/70 dark:text-emerald-100"
    : "rounded bg-amber-200 px-0.5 text-amber-950 dark:bg-amber-900/70 dark:text-amber-100";

  return (
    <section
      aria-label={t("similarity.sideBySideTitle")}
      className="rounded-2xl border border-indigo-200 bg-white p-5 shadow-xs dark:border-indigo-900 dark:bg-slate-900"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-3 dark:border-slate-800">
        <div>
          <h3 className="text-base font-semibold text-slate-900 dark:text-white">
            {t("similarity.sideBySideTitle")}
          </h3>
          <p className="text-xs text-slate-600 dark:text-slate-400">{matchLabel}</p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
            <input
              type="checkbox"
              checked={syncScroll}
              onChange={(e) => setSyncScroll(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 accent-indigo-600"
            />
            <ArrowLeftRight className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
            <span>{t("similarity.syncScrollLabel")}</span>
          </label>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t("similarity.closePreviewBtn")}</span>
          </button>
        </div>
      </div>

      {spans.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label={t("similarity.sideBySideTitle")}>
          {spans.map((sp, idx) => (
            <button
              key={`jump-${idx}-${sp.source_start}`}
              type="button"
              aria-pressed={activeSpanIdx === idx}
              onClick={() => jumpToSpan(idx)}
              className={`rounded-md border px-2 py-1 text-xs font-medium transition ${
                activeSpanIdx === idx
                  ? "border-indigo-600 bg-indigo-600 text-white"
                  : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300"
              }`}
            >
              {t("similarity.jumpSpanBtn", { index: idx + 1, words: sp.word_count })}
            </button>
          ))}
        </div>
      )}

      <div className="mt-4 grid gap-4 md:grid-cols-2">
        <div className="flex flex-col rounded-xl border border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-950">
          <div className="border-b border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 dark:border-slate-800 dark:text-slate-200">
            {t("similarity.leftPaneTitle")}
          </div>
          <div
            ref={leftPaneRef}
            data-testid="similarity-left-pane"
            onScroll={() => handlePaneScroll("left")}
            className="max-h-96 overflow-y-auto whitespace-pre-wrap p-3 font-sans text-xs leading-relaxed text-slate-800 dark:text-slate-200"
          >
            {leftSegments.length > 0
              ? leftSegments.map((seg, i) =>
                  seg.spanIndex !== null ? (
                    <mark
                      key={`l-${i}`}
                      data-span-idx={seg.spanIndex}
                      className={`${markBaseClass} ${
                        activeSpanIdx === seg.spanIndex ? "ring-2 ring-indigo-600" : ""
                      }`}
                    >
                      {seg.text}
                    </mark>
                  ) : (
                    <span key={`l-${i}`}>{seg.text}</span>
                  ),
                )
              : spans.map((sp, i) => (
                  <p key={`ls-${i}`} data-span-idx={i} className={`mb-2 ${markBaseClass}`}>
                    {sp.snippet}
                  </p>
                ))}
          </div>
        </div>

        <div className="flex flex-col rounded-xl border border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-950">
          <div className="border-b border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 dark:border-slate-800 dark:text-slate-200">
            {t("similarity.rightPaneTitle")}
          </div>
          {isMasked ? (
            <div className="flex flex-1 items-center justify-center p-6 text-center">
              <div className="max-w-sm space-y-2 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-950 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-100">
                <ShieldAlert className="mx-auto h-5 w-5 text-amber-700 dark:text-amber-400" aria-hidden="true" />
                <p>{t("similarity.maskedRightPaneNotice")}</p>
              </div>
            </div>
          ) : (
            <div
              ref={rightPaneRef}
              data-testid="similarity-right-pane"
              onScroll={() => handlePaneScroll("right")}
              className="max-h-96 overflow-y-auto whitespace-pre-wrap p-3 font-sans text-xs leading-relaxed text-slate-800 dark:text-slate-200"
            >
              {rightSegments.length > 0
                ? rightSegments.map((seg, i) =>
                    seg.spanIndex !== null ? (
                      <mark
                        key={`r-${i}`}
                        data-span-idx={seg.spanIndex}
                        className={`${markBaseClass} ${
                          activeSpanIdx === seg.spanIndex ? "ring-2 ring-indigo-600" : ""
                        }`}
                      >
                        {seg.text}
                      </mark>
                    ) : (
                      <span key={`r-${i}`}>{seg.text}</span>
                    ),
                  )
                : spans.map((sp, i) => (
                    <p key={`rs-${i}`} data-span-idx={i} className={`mb-2 ${markBaseClass}`}>
                      {sp.target_snippet ?? sp.snippet}
                    </p>
                  ))}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
