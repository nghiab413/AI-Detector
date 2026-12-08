/**
 * Stitch S08 Collapsible 6-Branch EXIF / XMP Tree Viewer with RBAC sensitive-field notice.
 */

import { ChevronDown, ChevronRight, ShieldAlert } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import type { ExifTree } from "../../schemas/api";

interface ExifXmpTreeViewerProps {
  exifTree: ExifTree | null | undefined;
}

const BRANCH_ORDER = [
  "camera",
  "lens",
  "timestamps",
  "software_and_ai",
  "color_and_image",
  "sensitive",
] as const;

type BranchKey = (typeof BRANCH_ORDER)[number];

export function ExifXmpTreeViewer({ exifTree }: ExifXmpTreeViewerProps): ReactNode {
  const { t } = useTranslation("analysis");
  const [openBranches, setOpenBranches] = useState<Record<BranchKey, boolean>>({
    camera: true,
    lens: true,
    timestamps: true,
    software_and_ai: true,
    color_and_image: false,
    sensitive: true,
  });

  if (!exifTree) {
    return (
      <section
        aria-label={t("exif.sectionAria")}
        className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
      >
        <h2 className="text-base font-semibold text-slate-900 dark:text-white">{t("exif.title")}</h2>
        <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">{t("exif.noTree")}</p>
      </section>
    );
  }

  const toggleBranch = (branch: BranchKey): void => {
    setOpenBranches((prev) => ({ ...prev, [branch]: !prev[branch] }));
  };

  return (
    <section
      aria-label={t("exif.sectionAria")}
      className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900 dark:text-white">{t("exif.title")}</h2>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">{t("exif.subtitle")}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {exifTree.has_exif && (
            <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 font-semibold text-indigo-900 dark:bg-indigo-950 dark:text-indigo-200">
              {t("exif.hasExif")}
            </span>
          )}
          {exifTree.has_xmp && (
            <span className="rounded-full bg-teal-100 px-2.5 py-0.5 font-semibold text-teal-900 dark:bg-teal-950 dark:text-teal-200">
              {t("exif.hasXmp")}
            </span>
          )}
        </div>
      </div>

      {exifTree.sensitive_redacted && (
        <div
          role="status"
          className="mt-3 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200"
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{t("exif.redactedNotice")}</span>
        </div>
      )}

      <div className="mt-4 divide-y divide-slate-200 rounded-xl border border-slate-200 dark:divide-slate-800 dark:border-slate-800">
        {BRANCH_ORDER.map((branch) => {
          const entries = Object.entries(exifTree[branch] ?? {});
          const expanded = openBranches[branch];
          return (
            <div key={branch}>
              <button
                type="button"
                aria-expanded={expanded}
                onClick={() => toggleBranch(branch)}
                className="flex w-full items-center justify-between px-4 py-2.5 text-left text-sm font-medium text-slate-900 hover:bg-slate-50 dark:text-white dark:hover:bg-slate-800/60"
              >
                <span className="flex items-center gap-2">
                  {expanded ? (
                    <ChevronDown className="h-4 w-4 text-slate-500" aria-hidden="true" />
                  ) : (
                    <ChevronRight className="h-4 w-4 text-slate-500" aria-hidden="true" />
                  )}
                  <span>{t(`exif.branches.${branch}`)}</span>
                </span>
                <span className="rounded-full bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  {entries.length}
                </span>
              </button>

              {expanded && (
                <div className="bg-slate-50/70 px-4 py-2.5 dark:bg-slate-950/50">
                  {branch === "sensitive" && exifTree.sensitive_redacted ? (
                    <p className="text-xs italic text-slate-500 dark:text-slate-400">
                      {t("exif.redactedNotice")}
                    </p>
                  ) : entries.length === 0 ? (
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {t("exif.branchEmpty")}
                    </p>
                  ) : (
                    <dl className="grid gap-2 sm:grid-cols-2">
                      {entries.map(([k, v]) => (
                        <div
                          key={k}
                          className="rounded-lg border border-slate-200/80 bg-white px-2.5 py-1.5 dark:border-slate-800 dark:bg-slate-900"
                        >
                          <dt className="truncate font-mono text-xs text-slate-500 dark:text-slate-400">
                            {k}
                          </dt>
                          <dd className="mt-0.5 break-words font-mono text-xs text-slate-900 dark:text-slate-100">
                            {v}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
