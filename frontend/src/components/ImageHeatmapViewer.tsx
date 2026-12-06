/**
 * Image forensics overlay viewer with heatmap toggle and CSP-safe stepped opacity slider.
 * Uses static Tailwind opacity classes (zero inline style attributes).
 */

import { Eye, EyeOff, Layers } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import type { DerivedArtifact } from "../schemas/api";

const OPACITY_CLASS_MAP: Record<number, string> = {
  0: "opacity-0",
  10: "opacity-10",
  20: "opacity-20",
  30: "opacity-30",
  40: "opacity-40",
  50: "opacity-50",
  60: "opacity-60",
  70: "opacity-70",
  80: "opacity-80",
  90: "opacity-90",
  100: "opacity-100",
};

export interface ImageHeatmapViewerProps {
  originalImageUrl: string | null;
  artifacts: DerivedArtifact[];
  filename?: string;
}

export function ImageHeatmapViewer({
  originalImageUrl,
  artifacts,
  filename,
}: ImageHeatmapViewerProps): ReactNode {
  const { t } = useTranslation("analysis");
  const [showOverlay, setShowOverlay] = useState(true);
  const [opacityStep, setOpacityStep] = useState(60);
  const [selectedKind, setSelectedKind] = useState<string>(artifacts[0]?.kind ?? "");

  const activeArtifact =
    artifacts.find((item) => item.kind === selectedKind) ?? artifacts[0] ?? null;
  const opacityClass = OPACITY_CLASS_MAP[opacityStep] ?? "opacity-60";

  return (
    <section
      aria-label={t("heatmap.sectionAria")}
      className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Layers className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
          <h3 className="text-base font-semibold text-slate-900 dark:text-white">
            {t("heatmap.title")}
          </h3>
        </div>

        {activeArtifact && (
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              role="switch"
              aria-checked={showOverlay}
              onClick={() => setShowOverlay((prev) => !prev)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:bg-slate-700"
            >
              {showOverlay ? (
                <Eye className="h-4 w-4 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
              ) : (
                <EyeOff className="h-4 w-4 text-slate-500" aria-hidden="true" />
              )}
              <span>{showOverlay ? t("heatmap.overlayOn") : t("heatmap.overlayOff")}</span>
            </button>

            <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
              <span>{t("heatmap.opacityLabel", { percent: opacityStep })}</span>
              <input
                type="range"
                min={0}
                max={100}
                step={10}
                value={opacityStep}
                disabled={!showOverlay}
                aria-label={t("heatmap.opacityAria")}
                onChange={(e) => setOpacityStep(Number(e.target.value))}
                className="h-2 w-28 accent-indigo-600 disabled:opacity-40"
              />
            </label>
          </div>
        )}
      </div>

      {artifacts.length > 1 && (
        <div className="mb-3 flex flex-wrap gap-2" role="tablist" aria-label={t("heatmap.tablistAria")}>
          {artifacts.map((art) => {
            const active = art.kind === activeArtifact?.kind;
            return (
              <button
                key={art.kind}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setSelectedKind(art.kind)}
                className={`rounded-lg px-3 py-1 text-xs font-medium transition ${
                  active
                    ? "bg-indigo-600 text-white"
                    : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                }`}
              >
                {art.label}
              </button>
            );
          })}
        </div>
      )}

      <div className="relative flex min-h-64 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-slate-100 dark:border-slate-800 dark:bg-slate-950">
        {originalImageUrl ? (
          <div className="relative inline-block max-w-full">
            <img
              src={originalImageUrl}
              alt={filename ? t("heatmap.originalAltNamed", { filename }) : t("heatmap.originalAltDefault")}
              className="block max-h-[460px] w-auto max-w-full object-contain"
            />
            {activeArtifact && showOverlay && (
              <img
                src={activeArtifact.url}
                alt={activeArtifact.label}
                className={`pointer-events-none absolute inset-0 h-full w-full object-contain transition-opacity ${opacityClass}`}
              />
            )}
          </div>
        ) : activeArtifact ? (
          <img
            src={activeArtifact.url}
            alt={activeArtifact.label}
            className="max-h-[460px] w-auto max-w-full object-contain"
          />
        ) : (
          <p className="p-6 text-sm text-slate-600 dark:text-slate-400">
            {t("heatmap.noOverlay")}
          </p>
        )}
      </div>

      {activeArtifact && (
        <p className="mt-2.5 text-xs text-slate-600 dark:text-slate-400">
          {t("heatmap.captionPrefix")} <strong>{activeArtifact.label}</strong> {t("heatmap.captionBody")}
        </p>
      )}
    </section>
  );
}
