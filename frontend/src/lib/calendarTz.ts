/**
 * DST-safe IANA timezone date/time utilities for Calendar views & Campaign date pickers.
 * Uses built-in `Intl.DateTimeFormat` without third-party heavy moment/dayjs bundles.
 */

export interface ZonedDateParts {
  year: number;
  month: number; // 1..12
  day: number; // 1..31
  hour: number; // 0..23
  minute: number; // 0..59
}

export const SUPPORTED_TIMEZONES = [
  "Asia/Ho_Chi_Minh",
  "UTC",
  "Asia/Tokyo",
  "Europe/London",
  "America/New_York",
] as const;

export function getZonedParts(dateInput: Date | string, timeZone: string): ZonedDateParts {
  const date = typeof dateInput === "string" ? new Date(dateInput) : dateInput;
  const fmt = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const parts = fmt.formatToParts(date);
  const map: Record<string, number> = {};
  for (const part of parts) {
    if (part.type !== "literal") {
      map[part.type] = Number.parseInt(part.value, 10);
    }
  }
  const hour = map.hour === 24 ? 0 : (map.hour ?? 0);
  return {
    year: map.year ?? 2026,
    month: map.month ?? 1,
    day: map.day ?? 1,
    hour,
    minute: map.minute ?? 0,
  };
}

export function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

/** Return `YYYY-MM-DD` in `timeZone`. */
export function toZonedDateKey(dateInput: Date | string, timeZone: string): string {
  const p = getZonedParts(dateInput, timeZone);
  return `${p.year}-${pad2(p.month)}-${pad2(p.day)}`;
}

/** Return `<input type="datetime-local">` value (`YYYY-MM-DDTHH:mm`) in `timeZone`. */
export function toZonedDateTimeLocalInput(dateInput: Date | string, timeZone: string): string {
  const p = getZonedParts(dateInput, timeZone);
  return `${p.year}-${pad2(p.month)}-${pad2(p.day)}T${pad2(p.hour)}:${pad2(p.minute)}`;
}

/**
 * Convert local wall-clock `(YYYY-MM-DDTHH:mm)` inside `timeZone` back to a UTC ISO string,
 * handling DST transitions cleanly using iterative offset refinement.
 */
export function zonedDateTimeLocalToIso(localValue: string, timeZone: string): string {
  const [datePart = "2026-01-01", timePart = "00:00"] = localValue.split("T");
  const [yStr, mStr, dStr] = datePart.split("-");
  const [hStr, minStr] = timePart.split(":");
  const targetYear = Number.parseInt(yStr ?? "2026", 10);
  const targetMonth = Number.parseInt(mStr ?? "1", 10);
  const targetDay = Number.parseInt(dStr ?? "1", 10);
  const targetHour = Number.parseInt(hStr ?? "0", 10);
  const targetMin = Number.parseInt(minStr ?? "0", 10);

  let candidateMs = Date.UTC(targetYear, targetMonth - 1, targetDay, targetHour, targetMin, 0);
  for (let i = 0; i < 3; i += 1) {
    const actual = getZonedParts(new Date(candidateMs), timeZone);
    const actualAsUtcMs = Date.UTC(
      actual.year,
      actual.month - 1,
      actual.day,
      actual.hour,
      actual.minute,
      0,
    );
    const desiredAsUtcMs = Date.UTC(
      targetYear,
      targetMonth - 1,
      targetDay,
      targetHour,
      targetMin,
      0,
    );
    const diff = desiredAsUtcMs - actualAsUtcMs;
    if (diff === 0) break;
    candidateMs += diff;
  }
  return new Date(candidateMs).toISOString();
}

/** Add `deltaDays` calendar days to `YYYY-MM-DD` cleanly in UTC calendar space. */
export function addCalendarDays(dateKey: string, deltaDays: number): string {
  const [y, m, d] = dateKey.split("-").map((v) => Number.parseInt(v, 10));
  const dt = new Date(Date.UTC(y ?? 2026, (m ?? 1) - 1, (d ?? 1) + deltaDays));
  return `${dt.getUTCFullYear()}-${pad2(dt.getUTCMonth() + 1)}-${pad2(dt.getUTCDate())}`;
}

/** Signed difference in whole calendar days (`b - a`) between two `YYYY-MM-DD` keys. */
export function diffCalendarDays(dateKeyA: string, dateKeyB: string): number {
  const [ay, am, ad] = dateKeyA.split("-").map((v) => Number.parseInt(v, 10));
  const [by, bm, bd] = dateKeyB.split("-").map((v) => Number.parseInt(v, 10));
  const msA = Date.UTC(ay ?? 2026, (am ?? 1) - 1, ad ?? 1);
  const msB = Date.UTC(by ?? 2026, (bm ?? 1) - 1, bd ?? 1);
  return Math.round((msB - msA) / 86_400_000);
}

/** Preserve local wall-clock HH:mm in `timeZone` when shifting a timestamp by `deltaDays` (DST-safe!). */
export function shiftZonedByDays(isoString: string, deltaDays: number, timeZone: string): string {
  const localKey = toZonedDateKey(isoString, timeZone);
  const parts = getZonedParts(isoString, timeZone);
  const shiftedKey = addCalendarDays(localKey, deltaDays);
  return zonedDateTimeLocalToIso(
    `${shiftedKey}T${pad2(parts.hour)}:${pad2(parts.minute)}`,
    timeZone,
  );
}

/** Move a timestamp to `(targetDateKey, targetHour)` preserving original minute in `timeZone`. */
export function moveZonedToDateHour(
  isoString: string,
  targetDateKey: string,
  targetHour: number,
  timeZone: string,
): string {
  const parts = getZonedParts(isoString, timeZone);
  const safeHour = Math.max(0, Math.min(23, targetHour));
  return zonedDateTimeLocalToIso(
    `${targetDateKey}T${pad2(safeHour)}:${pad2(parts.minute)}`,
    timeZone,
  );
}

/** Return `YYYY-MM-DD` array for Monday-first 42-day Month grid covering the month of `anchorDateKey`. */
export function buildMonthGridDays(anchorDateKey: string): string[] {
  const [y, m] = anchorDateKey.split("-").map((v) => Number.parseInt(v, 10));
  const firstOfMonth = new Date(Date.UTC(y ?? 2026, (m ?? 1) - 1, 1));
  const isoWeekday = (firstOfMonth.getUTCDay() + 6) % 7; // Mon=0..Sun=6
  const startKey = addCalendarDays(
    `${y}-${pad2(m ?? 1)}-01`,
    -isoWeekday,
  );
  return Array.from({ length: 42 }, (_, idx) => addCalendarDays(startKey, idx));
}

/** Return 7 `YYYY-MM-DD` days (Monday..Sunday) containing `anchorDateKey`. */
export function buildWeekDays(anchorDateKey: string): string[] {
  const [y, m, d] = anchorDateKey.split("-").map((v) => Number.parseInt(v, 10));
  const dt = new Date(Date.UTC(y ?? 2026, (m ?? 1) - 1, d ?? 1));
  const isoWeekday = (dt.getUTCDay() + 6) % 7;
  const mondayKey = addCalendarDays(anchorDateKey, -isoWeekday);
  return Array.from({ length: 7 }, (_, idx) => addCalendarDays(mondayKey, idx));
}

/** Format human-readable month header from `YYYY-MM-DD`. */
export function formatMonthTitle(
  anchorDateKey: string,
  locale: string,
): string {
  const [y, m] = anchorDateKey.split("-").map((v) => Number.parseInt(v, 10));
  const dt = new Date(Date.UTC(y ?? 2026, (m ?? 1) - 1, 15));
  return new Intl.DateTimeFormat(locale === "en" ? "en-US" : "vi-VN", {
    timeZone: "UTC",
    month: "long",
    year: "numeric",
  }).format(dt);
}

/** Format short day label like `T2 · 07/12` or `Mon 12/07`. */
export function formatDayHeaderLabel(dateKey: string, locale: string): string {
  const [y, m, d] = dateKey.split("-").map((v) => Number.parseInt(v, 10));
  const dt = new Date(Date.UTC(y ?? 2026, (m ?? 1) - 1, d ?? 1));
  return new Intl.DateTimeFormat(locale === "en" ? "en-US" : "vi-VN", {
    timeZone: "UTC",
    weekday: "short",
    day: "2-digit",
    month: "2-digit",
  }).format(dt);
}

export interface CampaignColorStyle {
  bar: string;
  dot: string;
  badge: string;
  border: string;
}

const INDIGO_CLASSES: CampaignColorStyle = {
  bar: "bg-indigo-600 text-white hover:bg-indigo-700",
  dot: "bg-indigo-500",
  badge:
    "bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950/60 dark:text-indigo-200 dark:border-indigo-800",
  border: "border-l-4 border-l-indigo-500",
};

/** Static Tailwind classes for the 8 CampaignColor values (zero inline style attributes). */
export const CAMPAIGN_COLOR_CLASSES: Record<string, CampaignColorStyle> = {
  indigo: INDIGO_CLASSES,
  teal: {
    bar: "bg-teal-600 text-white hover:bg-teal-700",
    dot: "bg-teal-500",
    badge:
      "bg-teal-50 text-teal-700 border-teal-200 dark:bg-teal-950/60 dark:text-teal-200 dark:border-teal-800",
    border: "border-l-4 border-l-teal-500",
  },
  amber: {
    bar: "bg-amber-600 text-white hover:bg-amber-700",
    dot: "bg-amber-500",
    badge:
      "bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-950/60 dark:text-amber-200 dark:border-amber-800",
    border: "border-l-4 border-l-amber-500",
  },
  rose: {
    bar: "bg-rose-600 text-white hover:bg-rose-700",
    dot: "bg-rose-500",
    badge:
      "bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/60 dark:text-rose-200 dark:border-rose-800",
    border: "border-l-4 border-l-rose-500",
  },
  emerald: {
    bar: "bg-emerald-600 text-white hover:bg-emerald-700",
    dot: "bg-emerald-500",
    badge:
      "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-200 dark:border-emerald-800",
    border: "border-l-4 border-l-emerald-500",
  },
  sky: {
    bar: "bg-sky-600 text-white hover:bg-sky-700",
    dot: "bg-sky-500",
    badge:
      "bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-950/60 dark:text-sky-200 dark:border-sky-800",
    border: "border-l-4 border-l-sky-500",
  },
  violet: {
    bar: "bg-violet-600 text-white hover:bg-violet-700",
    dot: "bg-violet-500",
    badge:
      "bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-950/60 dark:text-violet-200 dark:border-violet-800",
    border: "border-l-4 border-l-violet-500",
  },
  slate: {
    bar: "bg-slate-600 text-white hover:bg-slate-700",
    dot: "bg-slate-500",
    badge:
      "bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:border-slate-700",
    border: "border-l-4 border-l-slate-500",
  },
};

export function getCampaignColorClasses(color?: string): CampaignColorStyle {
  if (!color) return INDIGO_CLASSES;
  return CAMPAIGN_COLOR_CLASSES[color] ?? INDIGO_CLASSES;
}
