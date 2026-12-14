/**
 * Stitch S08 Forensics ELA/Overlay Viewer with Overlay vs Side-by-Side modes and Zoom (zero inline styles).
 */

import { Columns2, Crosshair, Eye, EyeOff, Layers, ZoomIn } from "lucide-react";
import { type PointerEvent, type ReactNode, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { DerivedArtifact } from "../schemas/api";
import type { ImageBboxAnchor, ReviewNoteOut } from "../schemas/review";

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
  annotations?: ReviewNoteOut[];
  selectedNoteId?: string | null;
  draftBbox?: ImageBboxAnchor | null;
  onDrawBbox?: (bbox: ImageBboxAnchor) => void;
  onSelectAnnotation?: (note: ReviewNoteOut) => void;
}

function parseImageBbox(raw: Record<string, unknown> | null | undefined): ImageBboxAnchor | null {
  if (!raw) return null;
  const x = Number(raw.x);
  const y = Number(raw.y);
  const w = Number(raw.w);
  const h = Number(raw.h);
  if (![x, y, w, h].every(Number.isFinite)) return null;
  if (w < 0.01 || h < 0.01) return null;
  return { x, y, w, h };
}

export function ImageHeatmapViewer({
  originalImageUrl,
  artifacts,
  filename,
  annotations = [],
  selectedNoteId,
  draftBbox,
  onDrawBbox,
  onSelectAnnotation,
}: ImageHeatmapViewerProps): ReactNode {
  const { t } = useTranslation(["analysis", "review"]);
  const [showOverlay, setShowOverlay] = useState(true);
  const [viewMode, setViewMode] = useState<"overlay" | "side_by_side">("overlay");
  const [opacityStep, setOpacityStep] = useState(60);
  const [zoom, setZoom] = useState<ZoomPreset>(100);
  const [selectedKind, setSelectedKind] = useState<string>(artifacts[0]?.kind ?? "");
  const [drawMode, setDrawMode] = useState(false);
  const [liveDragBox, setLiveDragBox] = useState<ImageBboxAnchor | null>(null);
  const dragOriginRef = useRef<{ x: number; y: number } | null>(null);

  const bboxAnnotations = annotations
    .filter((note) => note.anchor_type === "image_bbox")
    .map((note) => ({ note, bbox: parseImageBbox(note.anchor_json) }))
    .filter((item): item is { note: ReviewNoteOut; bbox: ImageBboxAnchor } => item.bbox !== null);

  const toNormalizedPoint = (ev: PointerEvent<SVGSVGElement>): { x: number; y: number } | null => {
    const rect = ev.currentTarget.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    const x = Math.min(1, Math.max(0, (ev.clientX - rect.left) / rect.width));
    const y = Math.min(1, Math.max(0, (ev.clientY - rect.top) / rect.height));
    return { x, y };
  };

  const handleSvgPointerDown = (ev: PointerEvent<SVGSVGElement>): void => {
    if (!drawMode || !onDrawBbox) return;
    const pt = toNormalizedPoint(ev);
    if (!pt) return;
    dragOriginRef.current = pt;
    setLiveDragBox({ x: pt.x, y: pt.y, w: 0.01, h: 0.01 });
  };

  const handleSvgPointerMove = (ev: PointerEvent<SVGSVGElement>): void => {
    const origin = dragOriginRef.current;
    if (!drawMode || !origin) return;
    const pt = toNormalizedPoint(ev);
    if (!pt) return;
    const x = Math.min(origin.x, pt.x);
    const y = Math.min(origin.y, pt.y);
    const w = Math.max(0.01, Math.min(1 - x, Math.abs(pt.x - origin.x)));
    const h = Math.max(0.01, Math.min(1 - y, Math.abs(pt.y - origin.y)));
    setLiveDragBox({ x, y, w, h });
  };

  const handleSvgPointerUp = (): void => {
    const origin = dragOriginRef.current;
    dragOriginRef.current = null;
    if (!drawMode || !origin || !liveDragBox || !onDrawBbox) return;
    const finalBox: ImageBboxAnchor = {
      x: Number(liveDragBox.x.toFixed(4)),
      y: Number(liveDragBox.y.toFixed(4)),
      w: Number(Math.max(0.01, liveDragBox.w).toFixed(4)),
      h: Number(Math.max(0.01, liveDragBox.h).toFixed(4)),
    };
    setLiveDragBox(null);
    setDrawMode(false);
    onDrawBbox(finalBox);
  };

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

          {onDrawBbox && originalImageUrl && (
            <button
              type="button"
              aria-pressed={drawMode}
              onClick={() => {
                setViewMode("overlay");
                setDrawMode((prev) => !prev);
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-semibold transition ${
                drawMode
                  ? "border-amber-600 bg-amber-600 text-white"
                  : "border-slate-300 bg-white text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              }`}
            >
              <Crosshair className="h-3.5 w-3.5" aria-hidden="true" />
              <span>
                {drawMode ? t("review:notes.stopDrawingBtn") : t("review:notes.drawRegionBtn")}
              </span>
            </button>
          )}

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
              {(bboxAnnotations.length > 0 || drawMode || draftBbox || liveDragBox) && (
                <svg
                  viewBox="0 0 1000 1000"
                  preserveAspectRatio="none"
                  aria-label={t("review:notes.anchorImage")}
                  onPointerDown={handleSvgPointerDown}
                  onPointerMove={handleSvgPointerMove}
                  onPointerUp={handleSvgPointerUp}
                  className={`absolute inset-0 h-full w-full ${
                    drawMode ? "cursor-crosshair" : "pointer-events-none"
                  }`}
                >
                  {bboxAnnotations.map(({ note, bbox }, index) => {
                    const isSel = note.id === selectedNoteId;
                    return (
                      <g
                        key={note.id}
                        className="pointer-events-auto cursor-pointer"
                        onClick={() => onSelectAnnotation?.(note)}
                      >
                        <rect
                          x={bbox.x * 1000}
                          y={bbox.y * 1000}
                          width={bbox.w * 1000}
                          height={bbox.h * 1000}
                          className={
                            isSel
                              ? "fill-indigo-500/25 stroke-indigo-600 stroke-[6]"
                              : note.visibility === "internal"
                                ? "fill-amber-400/20 stroke-amber-500 stroke-[4]"
                                : "fill-sky-400/20 stroke-sky-600 stroke-[4]"
                          }
                        />
                        <text
                          x={bbox.x * 1000 + 8}
                          y={bbox.y * 1000 + 26}
                          className="fill-slate-950 text-[24px] font-bold"
                        >
                          #{index + 1}
                        </text>
                      </g>
                    );
                  })}
                  {(() => {
                    const activeBox = liveDragBox ?? draftBbox;
                    if (!activeBox) return null;
                    return (
                      <rect
                        x={activeBox.x * 1000}
                        y={activeBox.y * 1000}
                        width={activeBox.w * 1000}
                        height={activeBox.h * 1000}
                        className="fill-amber-500/25 stroke-amber-600 stroke-[5] [stroke-dasharray:12_6]"
                      />
                    );
                  })()}
                </svg>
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
