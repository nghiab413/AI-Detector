/**
 * Stitch S05 Calendar Event Detail Dialog / Popover:
 * - Shows campaign schedule & ETag version
 * - Supports accessible date editing & +/- 1 day shift for Reviewers/Owners
 * - Strictly Read-Only for Author / Member / Guest or Archived campaigns
 */

import { ExternalLink, Flag, Lock, X } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { formatDateTime } from "../../i18n/vi";
import {
  getCampaignColorClasses,
  shiftZonedByDays,
  toZonedDateTimeLocalInput,
  zonedDateTimeLocalToIso,
} from "../../lib/calendarTz";
import type { CalendarEventOut } from "../../schemas/api";

export interface CalendarEventDetailPopoverProps {
  event: CalendarEventOut | null;
  timezone: string;
  saving: boolean;
  onClose: () => void;
  onSaveSchedule: (
    event: CalendarEventOut,
    next: { start_at: string; deadline: string; end_at: string },
  ) => Promise<void> | void;
}

export function CalendarEventDetailPopover({
  event,
  timezone,
  saving,
  onClose,
  onSaveSchedule,
}: CalendarEventDetailPopoverProps): ReactNode {
  const { t } = useTranslation(["calendar", "campaign", "common"]);
  const [startLocal, setStartLocal] = useState("");
  const [deadlineLocal, setDeadlineLocal] = useState("");
  const [endLocal, setEndLocal] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (event) {
      setStartLocal(toZonedDateTimeLocalInput(event.start_at, timezone));
      setDeadlineLocal(toZonedDateTimeLocalInput(event.deadline, timezone));
      setEndLocal(toZonedDateTimeLocalInput(event.end_at, timezone));
      setLocalError(null);
    }
  }, [event, timezone]);

  if (!event) return null;

  const canEdit = event.can_edit_schedule && event.status !== "archived";
  const cls = getCampaignColorClasses(event.color);

  const handleSubmit = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    if (!canEdit) return;
    if (!(startLocal <= deadlineLocal && deadlineLocal <= endLocal)) {
      setLocalError(t("feedback.invalidScheduleOrder", { ns: "calendar" }));
      return;
    }
    setLocalError(null);
    await onSaveSchedule(event, {
      start_at: zonedDateTimeLocalToIso(startLocal, timezone),
      deadline: zonedDateTimeLocalToIso(deadlineLocal, timezone),
      end_at: zonedDateTimeLocalToIso(endLocal, timezone),
    });
  };

  const handleQuickShiftDeadline = async (deltaDays: number): Promise<void> => {
    if (!canEdit) return;
    const nextDeadline = shiftZonedByDays(event.deadline, deltaDays, timezone);
    let nextStart = event.start_at;
    let nextEnd = event.end_at;
    if (nextDeadline < nextStart) nextStart = nextDeadline;
    if (nextDeadline > nextEnd) nextEnd = nextDeadline;
    await onSaveSchedule(event, {
      start_at: nextStart,
      deadline: nextDeadline,
      end_at: nextEnd,
    });
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="cal-popover-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4"
    >
      <div
        className={`w-full max-w-lg rounded-lg border border-light-outline-variant bg-light-surface p-5 shadow-xl dark:border-dark-outline-variant dark:bg-dark-surface ${cls.border}`}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className={`rounded-full border px-2.5 py-0.5 font-label text-label-sm ${cls.badge}`}>
                {t(`status.${event.status}`, { ns: "campaign" })}
              </span>
              <span className="font-mono text-xs text-light-on-surface-variant dark:text-dark-on-surface-variant">
                v{event.version}
              </span>
            </div>
            <h3
              id="cal-popover-title"
              className="font-headline text-headline-sm text-light-on-surface dark:text-dark-on-surface"
            >
              {event.title}
            </h3>
            <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {event.workspace_name}
            </p>
          </div>
          <button
            type="button"
            aria-label={t("actions.close", { ns: "common" })}
            onClick={onClose}
            className="rounded p-1.5 hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="mt-4 space-y-2 rounded bg-light-surface-container-low p-3 font-body text-body-sm dark:bg-dark-surface-container-low">
          <p>
            <span className="font-medium">{t("popover.window", { ns: "calendar" })}:</span>{" "}
            {formatDateTime(event.start_at, timezone)} → {formatDateTime(event.end_at, timezone)}
          </p>
          <p className="flex items-center gap-1.5 font-medium text-light-primary dark:text-dark-primary">
            <Flag className="h-3.5 w-3.5" aria-hidden="true" />
            <span>
              {t("popover.deadline", { ns: "calendar" })}: {formatDateTime(event.deadline, timezone)}
            </span>
          </p>
        </div>

        {canEdit ? (
          <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="font-label text-label-md">
                {t("popover.editDates", { ns: "calendar" })}
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleQuickShiftDeadline(-1)}
                  className="rounded border border-light-outline-variant px-2.5 py-1 font-label text-label-sm hover:bg-light-surface-container-low dark:border-dark-outline-variant"
                >
                  {t("popover.shiftMinusDay", { ns: "calendar" })}
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleQuickShiftDeadline(1)}
                  className="rounded border border-light-outline-variant px-2.5 py-1 font-label text-label-sm hover:bg-light-surface-container-low dark:border-dark-outline-variant"
                >
                  {t("popover.shiftPlusDay", { ns: "calendar" })}
                </button>
              </div>
            </div>

            {localError && (
              <p role="alert" className="text-xs font-medium text-rose-600">
                {localError}
              </p>
            )}

            <div className="grid grid-cols-1 gap-2.5">
              <label className="block">
                <span className="mb-1 block font-label text-label-sm">
                  {t("popover.startAt", { ns: "calendar" })}
                </span>
                <input
                  type="datetime-local"
                  value={startLocal}
                  onChange={(e) => setStartLocal(e.target.value)}
                  className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                />
              </label>
              <label className="block">
                <span className="mb-1 block font-label text-label-sm">
                  {t("popover.deadlineAt", { ns: "calendar" })}
                </span>
                <input
                  type="datetime-local"
                  value={deadlineLocal}
                  onChange={(e) => setDeadlineLocal(e.target.value)}
                  className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                />
              </label>
              <label className="block">
                <span className="mb-1 block font-label text-label-sm">
                  {t("popover.endAt", { ns: "calendar" })}
                </span>
                <input
                  type="datetime-local"
                  value={endLocal}
                  onChange={(e) => setEndLocal(e.target.value)}
                  className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                />
              </label>
            </div>

            <div className="flex items-center justify-between pt-2">
              <Link
                to={`/workspaces/${event.workspace_id}/campaigns/${event.id}`}
                className="inline-flex items-center gap-1.5 font-label text-label-md text-light-primary hover:underline dark:text-dark-primary"
              >
                <span>{t("popover.openDetail", { ns: "calendar" })}</span>
                <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
              <button
                type="submit"
                disabled={saving}
                className="rounded bg-light-primary px-4 py-2 font-label text-label-md text-light-on-primary hover:opacity-90 disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {saving
                  ? t("actions.saving", { ns: "common" })
                  : t("popover.applyDates", { ns: "calendar" })}
              </button>
            </div>
          </form>
        ) : (
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
            <p className="inline-flex items-center gap-1.5 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              <Lock className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>
                {event.status === "archived"
                  ? t("feedback.archivedReadOnly", { ns: "calendar" })
                  : t("grid.readOnlyHint", { ns: "calendar" })}
              </span>
            </p>
            <Link
              to={`/workspaces/${event.workspace_id}/campaigns/${event.id}`}
              className="inline-flex items-center gap-1.5 rounded bg-light-primary px-3.5 py-2 font-label text-label-md text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
            >
              <span>{t("popover.openDetail", { ns: "calendar" })}</span>
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>
        )}
      </div>
    </div>
  );
}
