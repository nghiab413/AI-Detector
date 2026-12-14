/**
 * Stitch S05 Calendar Views (`month`, `week`, `day`, `agenda`) with `@dnd-kit/core`:
 * - Draggable campaign bars (`move-block`), start/end edge handles, and Deadline flag pins
 * - Accessible `KeyboardSensor` + `PointerSensor` with zero inline `style=` attributes
 */

import {
  DndContext,
  type DragEndEvent,
  DragOverlay,
  type DragStartEvent,
  KeyboardSensor,
  PointerSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import { Flag, GripVertical, Plus } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { formatDateTime } from "../../i18n/vi";
import {
  addCalendarDays,
  buildMonthGridDays,
  buildWeekDays,
  diffCalendarDays,
  formatDayHeaderLabel,
  getCampaignColorClasses,
  getZonedParts,
  moveZonedToDateHour,
  pad2,
  shiftZonedByDays,
  toZonedDateKey,
} from "../../lib/calendarTz";
import type { CalendarEventOut } from "../../schemas/api";
import type { CalendarViewMode } from "./CalendarToolbar";

type DragKind = "move-block" | "resize-start" | "resize-end" | "drag-deadline";

interface DragPayload {
  kind: DragKind;
  campaignId: string;
  originDateKey: string;
}

export interface CalendarGridViewsProps {
  view: CalendarViewMode;
  anchorDateKey: string;
  todayKey: string;
  timezone: string;
  events: CalendarEventOut[];
  canQuickCreate: boolean;
  onSelectEvent: (ev: CalendarEventOut) => void;
  onQuickCreateDate: (dateKey: string) => void;
  onFocusDay: (dateKey: string) => void;
  onCommitScheduleMove: (
    event: CalendarEventOut,
    next: { start_at: string; deadline: string; end_at: string },
  ) => Promise<void> | void;
}

function DraggableChip({
  id,
  data,
  disabled,
  className,
  ariaLabel,
  onClick,
  children,
}: {
  id: string;
  data: DragPayload;
  disabled: boolean;
  className: string;
  ariaLabel?: string;
  onClick?: () => void;
  children: ReactNode;
}): ReactNode {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id,
    data,
    disabled,
  });
  return (
    <div
      ref={setNodeRef}
      {...(disabled ? { role: "button", tabIndex: 0 } : { ...listeners, ...attributes })}
      onClick={(e) => {
        e.stopPropagation();
        onClick?.();
      }}
      onKeyDown={(e) => {
        if ((e.key === "Enter" || e.key === " ") && onClick) {
          e.preventDefault();
          e.stopPropagation();
          onClick();
        }
      }}
      aria-label={ariaLabel}
      className={`${className} ${isDragging ? "opacity-40" : ""}`}
    >
      {children}
    </div>
  );
}

function DroppableCell({
  id,
  className,
  children,
}: {
  id: string;
  className: string;
  children: ReactNode;
}): ReactNode {
  const { setNodeRef, isOver } = useDroppable({ id });
  return (
    <div
      ref={setNodeRef}
      className={`${className} ${isOver ? "ring-2 ring-inset ring-light-primary dark:ring-dark-primary" : ""}`}
    >
      {children}
    </div>
  );
}

const HOURS = Array.from({ length: 24 }, (_, idx) => idx);

export function CalendarGridViews({
  view,
  anchorDateKey,
  todayKey,
  timezone,
  events,
  canQuickCreate,
  onSelectEvent,
  onQuickCreateDate,
  onFocusDay,
  onCommitScheduleMove,
}: CalendarGridViewsProps): ReactNode {
  const { t, i18n } = useTranslation("calendar");
  const [activeDragTitle, setActiveDragTitle] = useState<string | null>(null);
  const locale = i18n.resolvedLanguage ?? "vi";

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor),
  );

  const handleDragStart = (ev: DragStartEvent): void => {
    const data = ev.active.data.current as DragPayload | undefined;
    const match = data ? events.find((item) => item.id === data.campaignId) : undefined;
    setActiveDragTitle(match?.title ?? null);
  };

  const handleDragEnd = (ev: DragEndEvent): void => {
    setActiveDragTitle(null);
    if (!ev.over) return;
    const payload = ev.active.data.current as DragPayload | undefined;
    if (!payload) return;
    const campaign = events.find((item) => item.id === payload.campaignId);
    if (!campaign || !campaign.can_edit_schedule || campaign.status === "archived") return;

    const overId = String(ev.over.id);
    let targetDateKey = "";
    let targetHour: number | null = null;
    if (overId.startsWith("day:")) {
      targetDateKey = overId.slice(4);
    } else if (overId.startsWith("slot:")) {
      const [, datePart, hourPart] = overId.split(":");
      targetDateKey = datePart ?? "";
      targetHour = Number.parseInt(hourPart ?? "0", 10);
    }
    if (!targetDateKey) return;

    const deltaDays = diffCalendarDays(payload.originDateKey, targetDateKey);
    if (deltaDays === 0 && targetHour === null) return;

    if (payload.kind === "move-block") {
      void onCommitScheduleMove(campaign, {
        start_at: shiftZonedByDays(campaign.start_at, deltaDays, timezone),
        deadline: shiftZonedByDays(campaign.deadline, deltaDays, timezone),
        end_at: shiftZonedByDays(campaign.end_at, deltaDays, timezone),
      });
      return;
    }

    if (payload.kind === "resize-start") {
      let nextStart = shiftZonedByDays(campaign.start_at, deltaDays, timezone);
      if (nextStart > campaign.deadline) {
        nextStart = campaign.deadline;
      }
      void onCommitScheduleMove(campaign, {
        start_at: nextStart,
        deadline: campaign.deadline,
        end_at: campaign.end_at,
      });
      return;
    }

    if (payload.kind === "resize-end") {
      let nextEnd = shiftZonedByDays(campaign.end_at, deltaDays, timezone);
      if (nextEnd < campaign.deadline) {
        nextEnd = campaign.deadline;
      }
      void onCommitScheduleMove(campaign, {
        start_at: campaign.start_at,
        deadline: campaign.deadline,
        end_at: nextEnd,
      });
      return;
    }

    if (payload.kind === "drag-deadline") {
      const nextDeadline =
        targetHour !== null
          ? moveZonedToDateHour(campaign.deadline, targetDateKey, targetHour, timezone)
          : shiftZonedByDays(campaign.deadline, deltaDays, timezone);
      let nextStart = campaign.start_at;
      let nextEnd = campaign.end_at;
      if (nextDeadline < nextStart) nextStart = nextDeadline;
      if (nextDeadline > nextEnd) nextEnd = nextDeadline;
      void onCommitScheduleMove(campaign, {
        start_at: nextStart,
        deadline: nextDeadline,
        end_at: nextEnd,
      });
    }
  };

  if (view === "agenda") {
    const agendaRows = events
      .flatMap((ev) => [
        {
          key: `${ev.id}-start`,
          kind: "start" as const,
          timestamp: ev.start_at,
          dateKey: toZonedDateKey(ev.start_at, timezone),
          event: ev,
        },
        {
          key: `${ev.id}-deadline`,
          kind: "deadline" as const,
          timestamp: ev.deadline,
          dateKey: toZonedDateKey(ev.deadline, timezone),
          event: ev,
        },
        {
          key: `${ev.id}-end`,
          kind: "end" as const,
          timestamp: ev.end_at,
          dateKey: toZonedDateKey(ev.end_at, timezone),
          event: ev,
        },
      ])
      .sort((a, b) => a.timestamp.localeCompare(b.timestamp));

    if (agendaRows.length === 0) {
      return (
        <div className="rounded-md border border-dashed border-light-outline-variant p-10 text-center font-body text-body-md text-light-on-surface-variant dark:border-dark-outline-variant dark:text-dark-on-surface-variant">
          {t("agenda.empty")}
        </div>
      );
    }

    return (
      <div className="space-y-2">
        {agendaRows.map((row) => {
          const cls = getCampaignColorClasses(row.event.color);
          return (
            <button
              key={row.key}
              type="button"
              onClick={() => onSelectEvent(row.event)}
              className={`flex w-full items-center justify-between gap-4 rounded-md border border-light-outline-variant bg-light-surface p-3.5 text-left hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface dark:hover:bg-dark-surface-container-low ${cls.border}`}
            >
              <div className="space-y-0.5">
                <div className="flex items-center gap-2 font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                  {row.kind === "deadline" && (
                    <Flag className="h-3.5 w-3.5 text-rose-600" aria-hidden="true" />
                  )}
                  <span>{row.event.title}</span>
                </div>
                <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                  {row.kind === "start"
                    ? t("agenda.eventStart")
                    : row.kind === "deadline"
                      ? t("agenda.eventDeadline")
                      : t("agenda.eventEnd")}{" "}
                  · {row.event.workspace_name}
                </p>
              </div>
              <span className="shrink-0 font-label text-label-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {formatDateTime(row.timestamp, timezone)}
              </span>
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <DndContext sensors={sensors} onDragStart={handleDragStart} onDragEnd={handleDragEnd}>
      {view === "month" && (
        <MonthView
          anchorDateKey={anchorDateKey}
          todayKey={todayKey}
          timezone={timezone}
          events={events}
          canQuickCreate={canQuickCreate}
          onSelectEvent={onSelectEvent}
          onQuickCreateDate={onQuickCreateDate}
          onFocusDay={onFocusDay}
        />
      )}

      {(view === "week" || view === "day") && (
        <TimeGridView
          days={view === "week" ? buildWeekDays(anchorDateKey) : [anchorDateKey]}
          todayKey={todayKey}
          timezone={timezone}
          locale={locale}
          events={events}
          canQuickCreate={canQuickCreate}
          onSelectEvent={onSelectEvent}
          onQuickCreateDate={onQuickCreateDate}
        />
      )}

      <DragOverlay>
        {activeDragTitle ? (
          <div className="rounded bg-light-primary px-2.5 py-1 font-label text-label-sm text-light-on-primary shadow-md dark:bg-dark-primary dark:text-dark-on-primary">
            {activeDragTitle}
          </div>
        ) : null}
      </DragOverlay>
    </DndContext>
  );
}

function MonthView({
  anchorDateKey,
  todayKey,
  timezone,
  events,
  canQuickCreate,
  onSelectEvent,
  onQuickCreateDate,
  onFocusDay,
}: {
  anchorDateKey: string;
  todayKey: string;
  timezone: string;
  events: CalendarEventOut[];
  canQuickCreate: boolean;
  onSelectEvent: (ev: CalendarEventOut) => void;
  onQuickCreateDate: (dateKey: string) => void;
  onFocusDay: (dateKey: string) => void;
}): ReactNode {
  const { t } = useTranslation("calendar");
  const days = buildMonthGridDays(anchorDateKey);
  const currentMonth = anchorDateKey.slice(0, 7);
  const weekdayKeys = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;

  return (
    <div className="overflow-hidden rounded-md border border-light-outline-variant bg-light-surface dark:border-dark-outline-variant dark:bg-dark-surface">
      <div className="grid grid-cols-7 border-b border-light-outline-variant bg-light-surface-container-low text-center font-label text-label-sm text-light-on-surface-variant dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
        {weekdayKeys.map((wk) => (
          <div key={wk} className="py-2">
            {t(`weekdaysShort.${wk}`)}
          </div>
        ))}
      </div>

      <div className="grid grid-cols-7">
        {days.map((dayKey) => {
          const inMonth = dayKey.slice(0, 7) === currentMonth;
          const isToday = dayKey === todayKey;

          const dayEvents = events.filter((ev) => {
            const sKey = toZonedDateKey(ev.start_at, timezone);
            const eKey = toZonedDateKey(ev.end_at, timezone);
            return dayKey >= sKey && dayKey <= eKey;
          });
          const visible = dayEvents.slice(0, 3);
          const extra = dayEvents.length - visible.length;

          return (
            <DroppableCell
              key={dayKey}
              id={`day:${dayKey}`}
              className={`min-h-28 border-r border-b border-light-outline-variant p-1.5 dark:border-dark-outline-variant ${
                inMonth ? "" : "bg-light-surface-container-low/50 dark:bg-dark-surface-container-low/40"
              }`}
            >
              <div className="mb-1 flex items-center justify-between">
                <button
                  type="button"
                  onClick={() => onFocusDay(dayKey)}
                  className={`rounded-full px-1.5 py-0.5 text-xs font-medium ${
                    isToday
                      ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                      : inMonth
                        ? "text-light-on-surface dark:text-dark-on-surface"
                        : "text-light-on-surface-variant dark:text-dark-on-surface-variant"
                  }`}
                >
                  {Number.parseInt(dayKey.slice(8, 10), 10)}
                </button>
                {canQuickCreate && (
                  <button
                    type="button"
                    aria-label={t("grid.quickCreateSlot", { date: dayKey })}
                    onClick={() => onQuickCreateDate(dayKey)}
                    className="rounded p-0.5 text-light-on-surface-variant opacity-60 hover:bg-light-surface-container-low hover:opacity-100"
                  >
                    <Plus className="h-3 w-3" aria-hidden="true" />
                  </button>
                )}
              </div>

              <div className="space-y-1">
                {visible.map((ev) => {
                  const sKey = toZonedDateKey(ev.start_at, timezone);
                  const dlKey = toZonedDateKey(ev.deadline, timezone);
                  const eKey = toZonedDateKey(ev.end_at, timezone);
                  const isStart = dayKey === sKey;
                  const isDeadline = dayKey === dlKey;
                  const isEnd = dayKey === eKey;
                  const cls = getCampaignColorClasses(ev.color);
                  const editable = ev.can_edit_schedule && ev.status !== "archived";

                  return (
                    <div key={ev.id} className="flex items-center gap-0.5">
                      {editable && isStart && (
                        <DraggableChip
                          id={`resize-start:${ev.id}:${dayKey}`}
                          data={{ kind: "resize-start", campaignId: ev.id, originDateKey: dayKey }}
                          disabled={!editable}
                          ariaLabel={`Resize start ${ev.title}`}
                          className="cursor-ew-resize rounded-l bg-slate-300/80 px-0.5 py-0.5 text-[10px] dark:bg-slate-700"
                        >
                          ‹
                        </DraggableChip>
                      )}

                      <DraggableChip
                        id={`move:${ev.id}:${dayKey}`}
                        data={{ kind: "move-block", campaignId: ev.id, originDateKey: dayKey }}
                        disabled={!editable}
                        onClick={() => onSelectEvent(ev)}
                        ariaLabel={ev.title}
                        className={`flex-1 cursor-pointer truncate rounded px-1.5 py-0.5 text-[11px] font-medium ${cls.bar}`}
                      >
                        <span className="inline-flex items-center gap-1 truncate">
                          {isDeadline && <Flag className="h-2.5 w-2.5 shrink-0" aria-hidden="true" />}
                          <span className="truncate">{ev.title}</span>
                        </span>
                      </DraggableChip>

                      {editable && isDeadline && (
                        <DraggableChip
                          id={`deadline:${ev.id}:${dayKey}`}
                          data={{ kind: "drag-deadline", campaignId: ev.id, originDateKey: dayKey }}
                          disabled={!editable}
                          onClick={() => onSelectEvent(ev)}
                          ariaLabel={t("grid.dragDeadlineHint", { title: ev.title })}
                          className="cursor-grab rounded bg-rose-600 px-1 py-0.5 text-white hover:bg-rose-700"
                        >
                          <Flag className="h-2.5 w-2.5" aria-hidden="true" />
                        </DraggableChip>
                      )}

                      {editable && isEnd && (
                        <DraggableChip
                          id={`resize-end:${ev.id}:${dayKey}`}
                          data={{ kind: "resize-end", campaignId: ev.id, originDateKey: dayKey }}
                          disabled={!editable}
                          ariaLabel={`Resize end ${ev.title}`}
                          className="cursor-ew-resize rounded-r bg-slate-300/80 px-0.5 py-0.5 text-[10px] dark:bg-slate-700"
                        >
                          ›
                        </DraggableChip>
                      )}
                    </div>
                  );
                })}
                {extra > 0 && (
                  <button
                    type="button"
                    onClick={() => onFocusDay(dayKey)}
                    className="block w-full text-left text-[11px] font-medium text-light-primary hover:underline dark:text-dark-primary"
                  >
                    {t("grid.moreCount", { count: extra })}
                  </button>
                )}
              </div>
            </DroppableCell>
          );
        })}
      </div>
    </div>
  );
}

function TimeGridView({
  days,
  todayKey,
  timezone,
  locale,
  events,
  canQuickCreate,
  onSelectEvent,
  onQuickCreateDate,
}: {
  days: string[];
  todayKey: string;
  timezone: string;
  locale: string;
  events: CalendarEventOut[];
  canQuickCreate: boolean;
  onSelectEvent: (ev: CalendarEventOut) => void;
  onQuickCreateDate: (dateKey: string) => void;
}): ReactNode {
  const { t } = useTranslation("calendar");
  const isSingleDay = days.length === 1;

  return (
    <div className="overflow-x-auto rounded-md border border-light-outline-variant bg-light-surface dark:border-dark-outline-variant dark:bg-dark-surface">
      {/* Header row */}
      <div
        className={`grid border-b border-light-outline-variant bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface-container-low ${
          isSingleDay ? "grid-cols-[4.5rem_1fr]" : "grid-cols-[4.5rem_repeat(7,minmax(8rem,1fr))]"
        }`}
      >
        <div className="p-2 text-center font-label text-label-sm text-light-on-surface-variant">
          {t("grid.allDay")}
        </div>
        {days.map((dayKey) => (
          <div
            key={dayKey}
            className={`border-l border-light-outline-variant p-2 text-center font-label text-label-md dark:border-dark-outline-variant ${
              dayKey === todayKey ? "bg-light-primary/10 text-light-primary dark:text-dark-primary" : ""
            }`}
          >
            {formatDayHeaderLabel(dayKey, locale)}
          </div>
        ))}
      </div>

      {/* All-day campaign span bars */}
      <div
        className={`grid border-b border-light-outline-variant dark:border-dark-outline-variant ${
          isSingleDay ? "grid-cols-[4.5rem_1fr]" : "grid-cols-[4.5rem_repeat(7,minmax(8rem,1fr))]"
        }`}
      >
        <div className="p-2 text-xs text-light-on-surface-variant" />
        {days.map((dayKey) => {
          const spanning = events.filter((ev) => {
            const sKey = toZonedDateKey(ev.start_at, timezone);
            const eKey = toZonedDateKey(ev.end_at, timezone);
            return dayKey >= sKey && dayKey <= eKey;
          });
          return (
            <DroppableCell
              key={`all:${dayKey}`}
              id={`day:${dayKey}`}
              className="min-h-12 space-y-1 border-l border-light-outline-variant p-1 dark:border-dark-outline-variant"
            >
              {spanning.map((ev) => {
                const cls = getCampaignColorClasses(ev.color);
                const editable = ev.can_edit_schedule && ev.status !== "archived";
                return (
                  <DraggableChip
                    key={`span:${ev.id}:${dayKey}`}
                    id={`move:${ev.id}:${dayKey}`}
                    data={{ kind: "move-block", campaignId: ev.id, originDateKey: dayKey }}
                    disabled={!editable}
                    onClick={() => onSelectEvent(ev)}
                    className={`flex cursor-pointer items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium ${cls.bar}`}
                  >
                    {editable && <GripVertical className="h-3 w-3 shrink-0 opacity-75" aria-hidden="true" />}
                    <span className="truncate">{ev.title}</span>
                  </DraggableChip>
                );
              })}
            </DroppableCell>
          );
        })}
      </div>

      {/* Hourly timeline rows (00:00..23:00) */}
      <div className="max-h-[34rem] overflow-y-auto">
        {HOURS.map((hour) => (
          <div
            key={hour}
            className={`grid border-b border-light-outline-variant/60 dark:border-dark-outline-variant/60 ${
              isSingleDay ? "grid-cols-[4.5rem_1fr]" : "grid-cols-[4.5rem_repeat(7,minmax(8rem,1fr))]"
            }`}
          >
            <div className="px-2 py-2 text-right font-mono text-[11px] text-light-on-surface-variant">
              {pad2(hour)}:00
            </div>
            {days.map((dayKey) => {
              const slotPins = events.filter((ev) => {
                const dlKey = toZonedDateKey(ev.deadline, timezone);
                const dlHour = getZonedParts(ev.deadline, timezone).hour;
                return dlKey === dayKey && dlHour === hour;
              });
              return (
                <DroppableCell
                  key={`${dayKey}:${hour}`}
                  id={`slot:${dayKey}:${hour}`}
                  className="group relative min-h-10 border-l border-light-outline-variant p-1 dark:border-dark-outline-variant"
                >
                  {canQuickCreate && slotPins.length === 0 && (
                    <button
                      type="button"
                      aria-label={t("grid.quickCreateSlot", { date: addCalendarDays(dayKey, 0) })}
                      onClick={() => onQuickCreateDate(dayKey)}
                      className="hidden h-full w-full items-center justify-center text-xs text-light-on-surface-variant opacity-0 group-hover:flex group-hover:opacity-60"
                    >
                      +
                    </button>
                  )}
                  {slotPins.map((ev) => {
                    const cls = getCampaignColorClasses(ev.color);
                    const editable = ev.can_edit_schedule && ev.status !== "archived";
                    const parts = getZonedParts(ev.deadline, timezone);
                    return (
                      <DraggableChip
                        key={`pin:${ev.id}:${dayKey}:${hour}`}
                        id={`deadline-slot:${ev.id}:${dayKey}:${hour}`}
                        data={{ kind: "drag-deadline", campaignId: ev.id, originDateKey: dayKey }}
                        disabled={!editable}
                        onClick={() => onSelectEvent(ev)}
                        ariaLabel={t("grid.dragDeadlineHint", { title: ev.title })}
                        className={`flex cursor-grab items-center gap-1 rounded border px-1.5 py-0.5 text-[11px] font-medium ${cls.badge}`}
                      >
                        <Flag className="h-3 w-3 shrink-0 text-rose-600" aria-hidden="true" />
                        <span className="truncate">
                          {pad2(parts.hour)}:{pad2(parts.minute)} · {ev.title}
                        </span>
                      </DraggableChip>
                    );
                  })}
                </DroppableCell>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}
