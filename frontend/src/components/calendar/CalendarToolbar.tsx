/**
 * Stitch S05 Calendar Toolbar: Today / Prev / Next / View Switcher / Filters / Timezone / .ics Export.
 */

import { ChevronLeft, ChevronRight, Download, Globe } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { SUPPORTED_TIMEZONES } from "../../lib/calendarTz";
import type { WorkspaceMembership } from "../../schemas/api";

export type CalendarViewMode = "month" | "week" | "day" | "agenda";

export interface CalendarToolbarProps {
  periodLabel: string;
  view: CalendarViewMode;
  timezone: string;
  workspaceFilter: string;
  statusFilter: string;
  memberships: WorkspaceMembership[];
  exporting: boolean;
  onToday: () => void;
  onPrev: () => void;
  onNext: () => void;
  onChangeView: (view: CalendarViewMode) => void;
  onChangeTimezone: (tz: string) => void;
  onChangeWorkspace: (wsId: string) => void;
  onChangeStatus: (status: string) => void;
  onExportIcs: () => void;
}

const VIEW_MODES: readonly CalendarViewMode[] = ["month", "week", "day", "agenda"];
const STATUS_OPTIONS = ["all", "open", "draft", "closed", "archived"] as const;

export function CalendarToolbar({
  periodLabel,
  view,
  timezone,
  workspaceFilter,
  statusFilter,
  memberships,
  exporting,
  onToday,
  onPrev,
  onNext,
  onChangeView,
  onChangeTimezone,
  onChangeWorkspace,
  onChangeStatus,
  onExportIcs,
}: CalendarToolbarProps): ReactNode {
  const { t } = useTranslation(["calendar", "campaign"]);

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-light-outline-variant bg-light-surface p-3.5 dark:border-dark-outline-variant dark:bg-dark-surface">
      {/* Left navigation */}
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={onToday}
          className="rounded border border-light-outline-variant px-3 py-1.5 font-label text-label-md hover:bg-light-surface-container-low dark:border-dark-outline-variant"
        >
          {t("today", { ns: "calendar" })}
        </button>
        <div className="flex items-center">
          <button
            type="button"
            aria-label={t("prevPeriod", { ns: "calendar" })}
            onClick={onPrev}
            className="rounded p-1.5 hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
          >
            <ChevronLeft className="h-4 w-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            aria-label={t("nextPeriod", { ns: "calendar" })}
            onClick={onNext}
            className="rounded p-1.5 hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
          >
            <ChevronRight className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        <h2 className="font-headline text-headline-sm capitalize text-light-on-surface dark:text-dark-on-surface">
          {periodLabel}
        </h2>
      </div>

      {/* Filters & View Switcher */}
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label={t("allWorkspaces", { ns: "calendar" })}
          value={workspaceFilter}
          onChange={(e) => onChangeWorkspace(e.target.value)}
          className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
        >
          <option value="">{t("allWorkspaces", { ns: "calendar" })}</option>
          {memberships.map((m) => (
            <option key={m.workspace_id} value={m.workspace_id}>
              {m.workspace_name}
            </option>
          ))}
        </select>

        <select
          aria-label={t("allStatuses", { ns: "calendar" })}
          value={statusFilter}
          onChange={(e) => onChangeStatus(e.target.value)}
          className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
        >
          {STATUS_OPTIONS.map((st) => (
            <option key={st} value={st}>
              {st === "all"
                ? t("allStatuses", { ns: "calendar" })
                : t(`status.${st}`, { ns: "campaign" })}
            </option>
          ))}
        </select>

        <label className="inline-flex items-center gap-1.5 rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface">
          <Globe className="h-3.5 w-3.5 text-light-on-surface-variant" aria-hidden="true" />
          <select
            aria-label={t("timezoneLabel", { ns: "calendar" })}
            value={timezone}
            onChange={(e) => onChangeTimezone(e.target.value)}
            className="bg-transparent focus:outline-none"
          >
            {SUPPORTED_TIMEZONES.map((tz) => (
              <option key={tz} value={tz}>
                {tz}
              </option>
            ))}
          </select>
        </label>

        {/* 4-View Tabs */}
        <div
          role="tablist"
          aria-label={t("title", { ns: "calendar" })}
          className="inline-flex rounded border border-light-outline-variant bg-light-surface-container-low p-0.5 dark:border-dark-outline-variant dark:bg-dark-surface-container-low"
        >
          {VIEW_MODES.map((mode) => (
            <button
              key={mode}
              role="tab"
              aria-selected={view === mode}
              type="button"
              onClick={() => onChangeView(mode)}
              className={`rounded px-2.5 py-1 font-label text-label-md transition ${
                view === mode
                  ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                  : "text-light-on-surface-variant hover:text-light-on-surface dark:text-dark-on-surface-variant"
              }`}
            >
              {t(`views.${mode}`, { ns: "calendar" })}
            </button>
          ))}
        </div>

        <button
          type="button"
          disabled={exporting}
          onClick={onExportIcs}
          className="inline-flex items-center gap-1.5 rounded border border-light-outline-variant px-3 py-1.5 font-label text-label-md hover:bg-light-surface-container-low disabled:opacity-50 dark:border-dark-outline-variant"
        >
          <Download className="h-4 w-4" aria-hidden="true" />
          <span>{t("exportIcs", { ns: "calendar" })}</span>
        </button>
      </div>
    </div>
  );
}
