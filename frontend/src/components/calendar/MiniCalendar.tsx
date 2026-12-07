/**
 * Compact left-sidebar MiniCalendar for Stitch S05 Calendar navigation.
 */

import { ChevronLeft, ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { addCalendarDays, buildMonthGridDays, formatMonthTitle } from "../../lib/calendarTz";

export interface MiniCalendarProps {
  anchorDateKey: string;
  todayKey: string;
  onSelectDate: (dateKey: string) => void;
  onChangeMonth: (nextAnchorKey: string) => void;
}

export function MiniCalendar({
  anchorDateKey,
  todayKey,
  onSelectDate,
  onChangeMonth,
}: MiniCalendarProps): ReactNode {
  const { t, i18n } = useTranslation("calendar");
  const currentMonthPrefix = anchorDateKey.slice(0, 7);
  const days = buildMonthGridDays(anchorDateKey);
  const weekdayKeys = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;

  const shiftMonth = (deltaMonths: number): void => {
    const [y, m] = anchorDateKey.split("-").map((v) => Number.parseInt(v, 10));
    const dt = new Date(Date.UTC(y ?? 2026, (m ?? 1) - 1 + deltaMonths, 1));
    const nextKey = `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}-01`;
    onChangeMonth(nextKey);
  };

  return (
    <div className="rounded-md border border-light-outline-variant bg-light-surface p-3 dark:border-dark-outline-variant dark:bg-dark-surface">
      <div className="mb-2 flex items-center justify-between">
        <span className="font-label text-label-md capitalize text-light-on-surface dark:text-dark-on-surface">
          {formatMonthTitle(anchorDateKey, i18n.resolvedLanguage ?? "vi")}
        </span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            aria-label={t("prevPeriod")}
            onClick={() => shiftMonth(-1)}
            className="rounded p-1 hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
          >
            <ChevronLeft className="h-4 w-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            aria-label={t("nextPeriod")}
            onClick={() => shiftMonth(1)}
            className="rounded p-1 hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
          >
            <ChevronRight className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-7 gap-1 text-center font-label text-label-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
        {weekdayKeys.map((wk) => (
          <div key={wk} className="py-1">
            {t(`weekdaysShort.${wk}`)}
          </div>
        ))}
        {days.map((key) => {
          const inMonth = key.slice(0, 7) === currentMonthPrefix;
          const isToday = key === todayKey;
          const isSelected = key === anchorDateKey;
          return (
            <button
              key={key}
              type="button"
              onClick={() => onSelectDate(key)}
              aria-current={isToday ? "date" : undefined}
              className={`rounded-full py-1 text-xs transition ${
                isSelected
                  ? "bg-light-primary font-semibold text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                  : isToday
                    ? "border border-light-primary font-semibold text-light-primary dark:border-dark-primary dark:text-dark-primary"
                    : inMonth
                      ? "text-light-on-surface hover:bg-light-surface-container-low dark:text-dark-on-surface"
                      : "text-light-on-surface-variant/50 dark:text-dark-on-surface-variant/50"
              }`}
            >
              {Number.parseInt(key.slice(8, 10), 10)}
            </button>
          );
        })}
      </div>

      <div className="mt-2 flex justify-between border-t border-light-outline-variant pt-2 dark:border-dark-outline-variant">
        <button
          type="button"
          onClick={() => onSelectDate(todayKey)}
          className="font-label text-label-sm text-light-primary hover:underline dark:text-dark-primary"
        >
          {t("today")}
        </button>
        <button
          type="button"
          onClick={() => onSelectDate(addCalendarDays(anchorDateKey, 7))}
          className="font-label text-label-sm text-light-on-surface-variant hover:underline dark:text-dark-on-surface-variant"
        >
          +7d
        </button>
      </div>
    </div>
  );
}
