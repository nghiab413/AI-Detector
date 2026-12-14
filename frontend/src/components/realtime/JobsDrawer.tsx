/**
 * Stitch S07 - Background Jobs Slide-over Drawer.
 * Zero inline styles (uses standard Tailwind width utilities), WCAG 2.1 AA dialog,
 * paired status icons + colors, Cancel & Retry controls.
 */

import {
  Activity,
  AlertCircle,
  Ban,
  CheckCircle2,
  Clock,
  Loader2,
  RefreshCw,
  RotateCcw,
  X,
} from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { getActiveLocale } from "../../i18n";
import type { JobOut, JobStatus } from "../../schemas/api";
import { useRealtime } from "./RealtimeContext";

type FilterTab = "all" | "active" | "completed" | "failed";

function progressBarWidthClass(pct: number): string {
  if (pct <= 0) return "w-0";
  if (pct < 12) return "w-1/12";
  if (pct < 20) return "w-1/6";
  if (pct < 29) return "w-1/4";
  if (pct < 38) return "w-1/3";
  if (pct < 46) return "w-5/12";
  if (pct < 54) return "w-1/2";
  if (pct < 63) return "w-7/12";
  if (pct < 71) return "w-2/3";
  if (pct < 80) return "w-3/4";
  if (pct < 88) return "w-5/6";
  if (pct < 100) return "w-11/12";
  return "w-full";
}

function statusPillClasses(status: JobStatus): string {
  switch (status) {
    case "completed":
      return "bg-success-container text-on-success-container";
    case "failed":
      return "bg-error-container text-on-error-container";
    case "cancelled":
      return "bg-neutral-container text-on-neutral-container";
    case "running":
      return "bg-info-container text-on-info-container";
    default:
      return "bg-warning-container text-on-warning-container";
  }
}

function StatusIcon({ status }: { status: JobStatus }): ReactNode {
  switch (status) {
    case "completed":
      return <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />;
    case "failed":
      return <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />;
    case "cancelled":
      return <Ban className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />;
    case "running":
      return <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden="true" />;
    default:
      return <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />;
  }
}

function JobCard({
  job,
  busyId,
  onCancel,
  onRetry,
}: {
  job: JobOut;
  busyId: string | null;
  onCancel: (id: string) => Promise<void>;
  onRetry: (id: string) => Promise<void>;
}): ReactNode {
  const { t } = useTranslation(["notifications"]);
  const locale = getActiveLocale();
  const titleText = String(job.payload_json.title ?? job.resource_id ?? job.id.slice(0, 8));
  const typeLabel = t(`jobs.types.${job.job_type}`, {
    ns: "notifications",
    defaultValue: job.job_type,
  });
  const canCancel = (job.status === "queued" || job.status === "running") && !job.cancel_requested;
  const canRetry = job.status === "failed" || job.status === "cancelled";

  const formattedUpdated = useMemo(() => {
    try {
      return new Intl.DateTimeFormat(locale === "vi" ? "vi-VN" : "en-US", {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      }).format(new Date(job.updated_at));
    } catch {
      return job.updated_at;
    }
  }, [job.updated_at, locale]);

  return (
    <li className="rounded-md border border-light-outline-variant bg-light-surface p-3.5 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate font-title text-title-sm text-light-on-surface dark:text-dark-on-surface">
            {titleText}
          </p>
          <p className="mt-0.5 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {typeLabel} · {formattedUpdated}
          </p>
        </div>
        <span
          className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2.5 py-0.5 font-label text-label-sm ${statusPillClasses(job.status)}`}
        >
          <StatusIcon status={job.status} />
          <span>{t(`jobs.status.${job.status}`, { ns: "notifications" })}</span>
        </span>
      </div>

      <div className="mt-3 space-y-1">
        <div
          role="progressbar"
          aria-valuenow={job.progress}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label={titleText}
          className="h-1.5 w-full overflow-hidden rounded-full bg-light-surface-container-high dark:bg-dark-surface-container-high"
        >
          <div
            className={`h-full rounded-full transition-all ${
              job.status === "failed"
                ? "bg-error"
                : job.status === "completed"
                  ? "bg-success"
                  : "bg-light-primary dark:bg-dark-primary"
            } ${progressBarWidthClass(job.progress)}`}
          />
        </div>
        <div className="flex items-center justify-between font-mono text-mono-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
          <span className="tabular-nums">{job.progress}%</span>
          <span className="tabular-nums">
            {job.attempts}/{job.max_attempts}
          </span>
        </div>
      </div>

      {job.error_message && (
        <p className="mt-2 rounded bg-error-container/50 px-2 py-1 font-body text-body-sm text-on-error-container">
          {job.error_message}
        </p>
      )}

      {(canCancel || canRetry) && (
        <div className="mt-2.5 flex justify-end gap-2">
          {canCancel && (
            <button
              type="button"
              disabled={busyId === job.id}
              onClick={() => void onCancel(job.id)}
              className="rounded border border-light-outline-variant px-2.5 py-1 font-label text-label-sm text-light-on-surface transition hover:bg-light-surface-container-low disabled:opacity-50 dark:border-dark-outline-variant dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
            >
              {t("jobs.actions.cancel", { ns: "notifications" })}
            </button>
          )}
          {canRetry && (
            <button
              type="button"
              disabled={busyId === job.id}
              onClick={() => void onRetry(job.id)}
              className="inline-flex items-center gap-1 rounded bg-light-primary px-2.5 py-1 font-label text-label-sm text-light-on-primary transition hover:opacity-95 disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              <RotateCcw className="h-3 w-3" aria-hidden="true" />
              <span>{t("jobs.actions.retry", { ns: "notifications" })}</span>
            </button>
          )}
        </div>
      )}
    </li>
  );
}

export function JobsDrawer(): ReactNode {
  const { t } = useTranslation(["notifications", "common"]);
  const {
    jobs,
    connectionMode,
    jobsDrawerOpen,
    setJobsDrawerOpen,
    cancelJobById,
    retryJobById,
    refreshAll,
  } = useRealtime();

  const [tab, setTab] = useState<FilterTab>("all");
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    if (!jobsDrawerOpen) return;
    const onKeyDown = (event: KeyboardEvent): void => {
      if (event.key === "Escape") {
        setJobsDrawerOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [jobsDrawerOpen, setJobsDrawerOpen]);

  const filtered = useMemo(() => {
    switch (tab) {
      case "active":
        return jobs.filter((j) => j.status === "queued" || j.status === "running");
      case "completed":
        return jobs.filter((j) => j.status === "completed");
      case "failed":
        return jobs.filter((j) => j.status === "failed" || j.status === "cancelled");
      default:
        return jobs;
    }
  }, [jobs, tab]);

  if (!jobsDrawerOpen) return null;

  const statusBadge =
    connectionMode === "sse"
      ? {
          text: t("jobs.connectionSse", { ns: "notifications" }),
          cls: "bg-success-container text-on-success-container",
        }
      : connectionMode === "polling"
        ? {
            text: t("jobs.connectionPolling", { ns: "notifications" }),
            cls: "bg-info-container text-on-info-container",
          }
        : {
            text: t("jobs.connectionReconnecting", { ns: "notifications" }),
            cls: "bg-warning-container text-on-warning-container",
          };

  const handleCancel = async (id: string): Promise<void> => {
    setBusyId(id);
    try {
      await cancelJobById(id);
    } finally {
      setBusyId(null);
    }
  };

  const handleRetry = async (id: string): Promise<void> => {
    setBusyId(id);
    try {
      await retryJobById(id);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40 backdrop-blur-[1px]">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="jobs-drawer-title"
        className="flex h-full w-full max-w-md flex-col border-l border-light-outline-variant bg-light-surface-container-low shadow-2xl dark:border-dark-outline-variant dark:bg-dark-surface-container-low"
      >
        <div className="flex items-start justify-between gap-3 border-b border-light-outline-variant bg-light-surface px-5 py-4 dark:border-dark-outline-variant dark:bg-dark-surface">
          <div>
            <div className="flex items-center gap-2">
              <Activity
                className="h-4 w-4 text-light-primary dark:text-dark-primary"
                aria-hidden="true"
              />
              <h2
                id="jobs-drawer-title"
                className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface"
              >
                {t("jobs.title", { ns: "notifications" })}
              </h2>
            </div>
            <p className="mt-1 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("jobs.subtitle", { ns: "notifications" })}
            </p>
            <span
              className={`mt-2 inline-flex items-center rounded-full px-2.5 py-0.5 font-label text-label-sm ${statusBadge.cls}`}
            >
              {statusBadge.text}
            </span>
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => void refreshAll()}
              aria-label={t("jobs.actions.refresh", { ns: "notifications" })}
              className="rounded p-1.5 text-light-on-surface-variant transition hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
            >
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => setJobsDrawerOpen(false)}
              aria-label={t("actions.close", { ns: "common" })}
              className="rounded p-1.5 text-light-on-surface-variant transition hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Filter Tabs */}
        <div className="flex gap-1.5 border-b border-light-outline-variant bg-light-surface px-5 py-2.5 dark:border-dark-outline-variant dark:bg-dark-surface">
          {(["all", "active", "completed", "failed"] as const).map((key) => {
            const active = tab === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => setTab(key)}
                className={`rounded px-2.5 py-1 font-label text-label-sm transition ${
                  active
                    ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                    : "text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
                }`}
              >
                {t(`jobs.tabs.${key}`, { ns: "notifications" })}
              </button>
            );
          })}
        </div>

        {/* Job List */}
        <div className="flex-1 overflow-y-auto p-4">
          {filtered.length === 0 ? (
            <p className="py-12 text-center font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("jobs.empty", { ns: "notifications" })}
            </p>
          ) : (
            <ul className="space-y-3">
              {filtered.map((job) => (
                <JobCard
                  key={job.id}
                  job={job}
                  busyId={busyId}
                  onCancel={handleCancel}
                  onRetry={handleRetry}
                />
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
