/**
 * S05 Calendar Page (`/calendar`):
 * - Google Calendar-inspired layout with Left Sidebar (MiniCalendar + Campaign Checklist + Legend),
 *   Main Toolbar, 4 Views (Month/Week/Day/Agenda), `@dnd-kit/core` drag & drop with ETag `If-Match`,
 *   409 SCHEDULE_CONFLICT auto-sync banner, Undo schedule toast, `.ics` export, & keyboard shortcuts.
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Plus, RefreshCw, RotateCcw } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useToast } from "../components/ToastProvider";
import { CalendarEventDetailPopover } from "../components/calendar/CalendarEventDetailPopover";
import { CalendarGridViews } from "../components/calendar/CalendarGridViews";
import { CalendarToolbar, type CalendarViewMode } from "../components/calendar/CalendarToolbar";
import { MiniCalendar } from "../components/calendar/MiniCalendar";
import { CampaignWizardModal } from "../components/campaigns/CampaignWizardModal";
import {
  ApiError,
  downloadCalendarIcs,
  listCalendarEvents,
  patchCampaignSchedule,
} from "../lib/apiClient";
import {
  addCalendarDays,
  buildMonthGridDays,
  buildWeekDays,
  formatDayHeaderLabel,
  formatMonthTitle,
  getCampaignColorClasses,
  toZonedDateKey,
  zonedDateTimeLocalToIso,
} from "../lib/calendarTz";
import { useCan } from "../lib/permissions";
import { useAuth } from "../lib/useAuth";
import type { CalendarEventOut, CampaignStatus } from "../schemas/api";

interface UndoEntry {
  campaignId: string;
  title: string;
  currentEtag: string;
  previous: { start_at: string; deadline: string; end_at: string };
}

function isEditableInputTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName.toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") return true;
  if (target.isContentEditable) return true;
  return Boolean(target.closest("[role='dialog']"));
}

export function CalendarPage(): ReactNode {
  const { t, i18n } = useTranslation(["calendar", "campaign", "errors"]);
  const { isAuthenticated, user } = useAuth();
  const { can, memberships, activeWorkspaceId } = useCan();
  const { pushToast } = useToast();
  const queryClient = useQueryClient();

  const [timezone, setTimezone] = useState<string>(user?.timezone || "Asia/Ho_Chi_Minh");
  const todayKey = useMemo(() => toZonedDateKey(new Date(), timezone), [timezone]);
  const [view, setView] = useState<CalendarViewMode>("month");
  const [anchorDateKey, setAnchorDateKey] = useState<string>(todayKey);
  const [workspaceFilter, setWorkspaceFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [hiddenCampaignIds, setHiddenCampaignIds] = useState<Set<string>>(() => new Set());
  const [selectedEvent, setSelectedEvent] = useState<CalendarEventOut | null>(null);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [quickCreateDate, setQuickCreateDate] = useState<string | null>(null);
  const [savingSchedule, setSavingSchedule] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [conflictBanner, setConflictBanner] = useState<string | null>(null);
  const [lastUndo, setLastUndo] = useState<UndoEntry | null>(null);

  const manageableMemberships = memberships.filter((m) => can("campaign:manage", m.workspace_id));
  const createTargetWsId =
    (workspaceFilter && can("campaign:manage", workspaceFilter) ? workspaceFilter : null) ??
    (activeWorkspaceId && can("campaign:manage", activeWorkspaceId) ? activeWorkspaceId : null) ??
    manageableMemberships[0]?.workspace_id ??
    "";
  const canQuickCreate = Boolean(createTargetWsId);

  const queryRange = useMemo(() => {
    let startKey = anchorDateKey;
    let endKey = anchorDateKey;
    if (view === "month") {
      const grid = buildMonthGridDays(anchorDateKey);
      startKey = grid[0] ?? anchorDateKey;
      endKey = grid[grid.length - 1] ?? anchorDateKey;
    } else if (view === "week") {
      const wk = buildWeekDays(anchorDateKey);
      startKey = wk[0] ?? anchorDateKey;
      endKey = wk[wk.length - 1] ?? anchorDateKey;
    } else if (view === "agenda") {
      startKey = addCalendarDays(anchorDateKey, -7);
      endKey = addCalendarDays(anchorDateKey, 60);
    } else {
      startKey = anchorDateKey;
      endKey = anchorDateKey;
    }
    return {
      startIso: zonedDateTimeLocalToIso(`${startKey}T00:00`, timezone),
      endIso: zonedDateTimeLocalToIso(`${addCalendarDays(endKey, 1)}T00:00`, timezone),
    };
  }, [view, anchorDateKey, timezone]);

  const calendarQuery = useQuery({
    queryKey: ["calendar", "events", queryRange.startIso, queryRange.endIso, workspaceFilter, timezone],
    queryFn: () =>
      listCalendarEvents({
        start: queryRange.startIso,
        end: queryRange.endIso,
        workspace_id: workspaceFilter || undefined,
        timezone,
      }),
    enabled: isAuthenticated,
  });

  const navigatePeriod = useCallback(
    (direction: -1 | 1): void => {
      if (view === "month") {
        const [y, m] = anchorDateKey.split("-").map((v) => Number.parseInt(v, 10));
        const dt = new Date(Date.UTC(y ?? 2026, (m ?? 1) - 1 + direction, 1));
        setAnchorDateKey(
          `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}-01`,
        );
      } else if (view === "week") {
        setAnchorDateKey((prev) => addCalendarDays(prev, direction * 7));
      } else if (view === "day") {
        setAnchorDateKey((prev) => addCalendarDays(prev, direction));
      } else {
        setAnchorDateKey((prev) => addCalendarDays(prev, direction * 14));
      }
    },
    [view, anchorDateKey],
  );

  // Keyboard shortcuts (←/→/T/M/W/D/A), strictly disabled inside form controls/modals
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent): void => {
      if (e.metaKey || e.ctrlKey || e.altKey || isEditableInputTarget(e.target)) {
        return;
      }
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        navigatePeriod(-1);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        navigatePeriod(1);
      } else {
        const upper = e.key.toUpperCase();
        if (upper === "T") {
          setAnchorDateKey(todayKey);
        } else if (upper === "M") {
          setView("month");
        } else if (upper === "W") {
          setView("week");
        } else if (upper === "D") {
          setView("day");
        } else if (upper === "A") {
          setView("agenda");
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [navigatePeriod, todayKey]);

  const allItems = calendarQuery.data?.items ?? [];
  const statusFiltered = allItems.filter((item) =>
    statusFilter === "all" ? true : item.status === statusFilter,
  );
  const visibleItems = statusFiltered.filter((item) => !hiddenCampaignIds.has(item.id));

  const syncConflictDetailsIntoCache = (campaignId: string, err: ApiError): void => {
    const map = new Map(err.details.map((d) => [d.field, d.message]));
    const nextStart = map.get("start_at");
    const nextDeadline = map.get("deadline");
    const nextEnd = map.get("end_at");
    const nextEtag = map.get("etag");
    const nextVersionRaw = map.get("version");
    const nextStatus = map.get("status") as CampaignStatus | undefined;

    if (!nextStart || !nextDeadline || !nextEnd || !nextEtag) return;
    const nextVersion = nextVersionRaw ? Number.parseInt(nextVersionRaw, 10) : undefined;

    queryClient.setQueriesData({ queryKey: ["calendar", "events"] }, (old: unknown) => {
      if (!old || typeof old !== "object" || !("items" in old)) return old;
      const prev = old as { items: CalendarEventOut[] };
      return {
        ...prev,
        items: prev.items.map((item) =>
          item.id === campaignId
            ? {
                ...item,
                start_at: nextStart,
                deadline: nextDeadline,
                end_at: nextEnd,
                etag: nextEtag,
                version: Number.isFinite(nextVersion) ? (nextVersion as number) : item.version,
                status: nextStatus ?? item.status,
              }
            : item,
        ),
      };
    });
  };

  const handleCommitSchedule = async (
    event: CalendarEventOut,
    next: { start_at: string; deadline: string; end_at: string },
  ): Promise<void> => {
    setConflictBanner(null);
    setSavingSchedule(true);
    try {
      const updated = await patchCampaignSchedule(event.id, event.etag, next);
      setLastUndo({
        campaignId: event.id,
        title: event.title,
        currentEtag: updated.etag,
        previous: {
          start_at: event.start_at,
          deadline: event.deadline,
          end_at: event.end_at,
        },
      });
      setSelectedEvent(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["calendar"] }),
        queryClient.invalidateQueries({ queryKey: ["campaigns"] }),
      ]);
      pushToast({
        variant: "success",
        title: t("feedback.scheduleSaved", { ns: "calendar", title: event.title }),
      });
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 409 && err.code === "SCHEDULE_CONFLICT") {
        syncConflictDetailsIntoCache(event.id, err);
        setConflictBanner(t("feedback.conflictBanner", { ns: "calendar", title: event.title }));
        setSelectedEvent(null);
        await queryClient.invalidateQueries({ queryKey: ["calendar"] });
      } else {
        pushToast({
          variant: "error",
          title: err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }),
        });
      }
    } finally {
      setSavingSchedule(false);
    }
  };

  const handleUndoLast = async (): Promise<void> => {
    const targetUndo = lastUndo;
    if (!targetUndo) return;
    setSavingSchedule(true);
    try {
      await patchCampaignSchedule(targetUndo.campaignId, targetUndo.currentEtag, targetUndo.previous);
      setLastUndo(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["calendar"] }),
        queryClient.invalidateQueries({ queryKey: ["campaigns"] }),
      ]);
      pushToast({ variant: "info", title: t("feedback.undone", { ns: "calendar" }) });
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 409 && err.code === "SCHEDULE_CONFLICT") {
        syncConflictDetailsIntoCache(targetUndo.campaignId, err);
        setConflictBanner(
          t("feedback.conflictBanner", { ns: "calendar", title: targetUndo.title }),
        );
        setLastUndo(null);
        await queryClient.invalidateQueries({ queryKey: ["calendar"] });
      } else {
        pushToast({
          variant: "error",
          title: err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }),
        });
      }
    } finally {
      setSavingSchedule(false);
    }
  };

  const handleExportIcs = async (): Promise<void> => {
    setExporting(true);
    try {
      const blob = await downloadCalendarIcs({
        start: queryRange.startIso,
        end: queryRange.endIso,
        workspace_id: workspaceFilter || undefined,
        timezone,
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "aidetector-campaigns.ics";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      pushToast({ variant: "success", title: t("exportSuccess", { ns: "calendar" }) });
    } catch (err: unknown) {
      pushToast({
        variant: "error",
        title: err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }),
      });
    } finally {
      setExporting(false);
    }
  };

  const locale = i18n.resolvedLanguage ?? "vi";
  const periodLabel =
    view === "day"
      ? formatDayHeaderLabel(anchorDateKey, locale)
      : formatMonthTitle(anchorDateKey, locale);

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
          {t("title", { ns: "calendar" })}
        </h1>
        <p className="font-body text-xs text-light-on-surface-variant dark:text-dark-on-surface-variant">
          {t("shortcutsHint", { ns: "calendar" })}
        </p>
      </div>

      {conflictBanner && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-amber-300 bg-amber-50 px-4 py-3 text-amber-900 dark:border-amber-700 dark:bg-amber-950/50 dark:text-amber-100"
        >
          <div className="flex items-center gap-2 font-body text-body-md">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{conflictBanner}</span>
          </div>
          <button
            type="button"
            onClick={() => {
              setConflictBanner(null);
              void queryClient.invalidateQueries({ queryKey: ["calendar"] });
            }}
            className="inline-flex items-center gap-1.5 rounded bg-amber-700 px-3 py-1.5 font-label text-label-sm text-white hover:bg-amber-800"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t("feedback.reloadButton", { ns: "calendar" })}</span>
          </button>
        </div>
      )}

      {lastUndo && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-100">
          <span className="font-body text-body-sm">
            {t("feedback.scheduleSaved", { ns: "calendar", title: lastUndo.title })}
          </span>
          <button
            type="button"
            disabled={savingSchedule}
            onClick={() => void handleUndoLast()}
            className="inline-flex items-center gap-1 rounded border border-emerald-400 px-2.5 py-1 font-label text-label-sm hover:bg-emerald-100 dark:border-emerald-700"
          >
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t("feedback.undo", { ns: "calendar" })}</span>
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[17rem_1fr]">
        {/* Google Calendar Left Sidebar */}
        <aside className="space-y-4">
          {canQuickCreate && (
            <button
              type="button"
              onClick={() => {
                setQuickCreateDate(anchorDateKey);
                setWizardOpen(true);
              }}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-light-primary px-4 py-2.5 font-label text-label-lg text-light-on-primary shadow-sm hover:opacity-90 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>{t("createButton", { ns: "calendar" })}</span>
            </button>
          )}

          <MiniCalendar
            anchorDateKey={anchorDateKey}
            todayKey={todayKey}
            onSelectDate={(key) => {
              setAnchorDateKey(key);
              setView("day");
            }}
            onChangeMonth={(nextAnchor) => setAnchorDateKey(nextAnchor)}
          />

          <div className="rounded-md border border-light-outline-variant bg-light-surface p-3.5 space-y-2.5 dark:border-dark-outline-variant dark:bg-dark-surface">
            <h2 className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
              {t("sidebar.visibleCampaigns", { ns: "calendar" })}
            </h2>
            {statusFiltered.length === 0 ? (
              <p className="font-body text-xs text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("sidebar.noEvents", { ns: "calendar" })}
              </p>
            ) : (
              <div className="space-y-1.5">
                {statusFiltered.map((item) => {
                  const cls = getCampaignColorClasses(item.color);
                  const checked = !hiddenCampaignIds.has(item.id);
                  return (
                    <label
                      key={item.id}
                      className="flex cursor-pointer items-center gap-2 font-body text-body-sm"
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => {
                          setHiddenCampaignIds((prev) => {
                            const next = new Set(prev);
                            if (next.has(item.id)) next.delete(item.id);
                            else next.add(item.id);
                            return next;
                          });
                        }}
                        className="h-4 w-4 accent-light-primary"
                      />
                      <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${cls.dot}`} />
                      <span className="truncate">{item.title}</span>
                    </label>
                  );
                })}
              </div>
            )}

            <div className="border-t border-light-outline-variant pt-2.5 text-xs text-light-on-surface-variant dark:border-dark-outline-variant dark:text-dark-on-surface-variant space-y-1">
              <p className="font-medium">{t("sidebar.legendTitle", { ns: "calendar" })}</p>
              <p>{t("sidebar.legendSpan", { ns: "calendar" })}</p>
              <p>{t("sidebar.legendPin", { ns: "calendar" })}</p>
            </div>
          </div>
        </aside>

        {/* Main Calendar Area */}
        <div className="space-y-4">
          <CalendarToolbar
            periodLabel={periodLabel}
            view={view}
            timezone={timezone}
            workspaceFilter={workspaceFilter}
            statusFilter={statusFilter}
            memberships={memberships}
            exporting={exporting}
            onToday={() => setAnchorDateKey(todayKey)}
            onPrev={() => navigatePeriod(-1)}
            onNext={() => navigatePeriod(1)}
            onChangeView={setView}
            onChangeTimezone={setTimezone}
            onChangeWorkspace={setWorkspaceFilter}
            onChangeStatus={setStatusFilter}
            onExportIcs={() => void handleExportIcs()}
          />

          {calendarQuery.isLoading ? (
            <div
              role="status"
              className="h-80 animate-pulse rounded-md bg-light-surface-container-low dark:bg-dark-surface-container-low"
            />
          ) : (
            <CalendarGridViews
              view={view}
              anchorDateKey={anchorDateKey}
              todayKey={todayKey}
              timezone={timezone}
              events={visibleItems}
              canQuickCreate={canQuickCreate}
              onSelectEvent={setSelectedEvent}
              onQuickCreateDate={(dateKey) => {
                setQuickCreateDate(dateKey);
                setWizardOpen(true);
              }}
              onFocusDay={(dateKey) => {
                setAnchorDateKey(dateKey);
                setView("day");
              }}
              onCommitScheduleMove={handleCommitSchedule}
            />
          )}
        </div>
      </div>

      <CalendarEventDetailPopover
        event={selectedEvent}
        timezone={timezone}
        saving={savingSchedule}
        onClose={() => setSelectedEvent(null)}
        onSaveSchedule={handleCommitSchedule}
      />

      {createTargetWsId && (
        <CampaignWizardModal
          open={wizardOpen}
          workspaceId={createTargetWsId}
          workspaceTimezone={timezone}
          initialDateKey={quickCreateDate}
          onClose={() => setWizardOpen(false)}
          onSaved={async () => {
            await Promise.all([
              queryClient.invalidateQueries({ queryKey: ["calendar"] }),
              queryClient.invalidateQueries({ queryKey: ["campaigns"] }),
            ]);
          }}
        />
      )}
    </section>
  );
}
