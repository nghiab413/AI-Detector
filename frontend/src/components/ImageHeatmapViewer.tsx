/**
 * Stitch S08 Forensics ELA/Overlay Viewer with Overlay vs Side-by-Side modes and Zoom (zero inline styles).
 */

import { Columns2, Eye, EyeOff, Layers, ZoomIn } from "lucide-react";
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

type ZoomPreset = 100 | 150 | 200 | 300;
const ZOOM_CLASS_MAP: Record<ZoomPreset, string> = {
  100: "w-full max-w-full",
  150: "w-[150%] max-w-none",
  200: "w-[200%] max-w-none",
  300: "w-[300%] max-w-none",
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
  const [viewMode, setViewMode] = useState<"overlay" | "side_by_side">("overlay");
  const [opacityStep, setOpacityStep] = useState(60);
  const [zoom, setZoom] = useState<ZoomPreset>(100);
  const [selectedKind, setSelectedKind] = useState<string>(artifacts[0]?.kind ?? "");

  const activeArtifact =
    artifacts.find((item) => item.kind === selectedKind) ?? artifacts[0] ?? null;
  const opacityClass = OPACITY_CLASS_MAP[opacityStep] ?? "opacity-60";
  const zoomCls = ZOOM_CLASS_MAP[zoom];
  const origAlt = filename
    ? t("heatmap.originalAltNamed", { filename })
    : t("heatmap.originalAltDefault");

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

        <div className="flex flex-wrap items-center gap-3">
          {activeArtifact && originalImageUrl && (
            <div className="inline-flex rounded-lg border border-slate-300 bg-slate-50 p-0.5 dark:border-slate-700 dark:bg-slate-950">
              <button
                type="button"
                aria-pressed={viewMode === "overlay"}
                onClick={() => setViewMode("overlay")}
                className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                  viewMode === "overlay"
                    ? "bg-indigo-600 text-white"
                    : "text-slate-700 hover:bg-slate-200 dark:text-slate-300 dark:hover:bg-slate-800"
                }`}
              >
                {t("heatmap.modeOverlay")}
              </button>
              <button
                type="button"
                aria-pressed={viewMode === "side_by_side"}
                onClick={() => setViewMode("side_by_side")}
                className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-semibold transition ${
                  viewMode === "side_by_side"
                    ? "bg-indigo-600 text-white"
                    : "text-slate-700 hover:bg-slate-200 dark:text-slate-300 dark:hover:bg-slate-800"
                }`}
              >
                <Columns2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("heatmap.modeSideBySide")}</span>
              </button>
            </div>
          )}

          <label className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-700 dark:text-slate-300">
            <ZoomIn className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
            <span>{t("heatmap.zoomLabel")}</span>
            <select
              aria-label={t("heatmap.zoomAria")}
              value={zoom}
              onChange={(e) => setZoom(Number(e.target.value) as ZoomPreset)}
              className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
            >
              <option value={100}>100%</option>
              <option value={150}>150%</option>
              <option value={200}>200%</option>
              <option value={300}>300%</option>
            </select>
          </label>

          {activeArtifact && viewMode === "overlay" && (
            <>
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
            </>
          )}
        </div>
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

      {viewMode === "side_by_side" && originalImageUrl && activeArtifact ? (
        <div className="grid gap-3 md:grid-cols-2">
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-slate-100 dark:border-slate-800 dark:bg-slate-950">
            <div className="border-b border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200">
              {t("heatmap.originalPaneTitle")}
            </div>
            <div className="max-h-[460px] overflow-auto p-2">
              <img src={originalImageUrl} alt={origAlt} className={`block h-auto object-contain ${zoomCls}`} />
            </div>
          </div>
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-slate-100 dark:border-slate-800 dark:bg-slate-950">
            <div className="border-b border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200">
              {t("heatmap.elaPaneTitle")}
            </div>
            <div className="max-h-[460px] overflow-auto p-2">
              <img
                src={activeArtifact.url}
                alt={activeArtifact.label}
                className={`block h-auto object-contain ${zoomCls}`}
              />
            </div>
          </div>
        </div>
      ) : (
        <div className="relative flex min-h-64 max-h-[480px] items-center justify-center overflow-auto rounded-xl border border-slate-200 bg-slate-100 dark:border-slate-800 dark:bg-slate-950">
          {originalImageUrl ? (
            <div className={`relative inline-block ${zoomCls}`}>
              <img
                src={originalImageUrl}
                alt={origAlt}
                className="block max-h-[460px] w-full object-contain"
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
              className={`max-h-[460px] h-auto object-contain ${zoomCls}`}
            />
          ) : (
            <p className="p-6 text-sm text-slate-600 dark:text-slate-400">
              {t("heatmap.noOverlay")}
            </p>
          )}
        </div>
      )}

      {activeArtifact && (
        <p className="mt-2.5 text-xs text-slate-600 dark:text-slate-400">
          {t("heatmap.captionPrefix")} <strong>{activeArtifact.label}</strong> {t("heatmap.captionBody")}
        </p>
      )}
    </section>
  );
}
