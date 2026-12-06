/**
 * Locale-aware Intl.* formatters for dates, numbers, percentages, and byte sizes.
 */

export type SupportedLocale = "vi" | "en";

function intlLocaleTag(locale: SupportedLocale): string {
  return locale === "en" ? "en-US" : "vi-VN";
}

export function formatDateTime(
  iso: string | null | undefined,
  options: { locale?: SupportedLocale; timeZone?: string } = {},
): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const locale = options.locale ?? "vi";
  try {
    return new Intl.DateTimeFormat(intlLocaleTag(locale), {
      dateStyle: "short",
      timeStyle: "short",
      timeZone: options.timeZone || "Asia/Ho_Chi_Minh",
    }).format(date);
  } catch {
    return new Intl.DateTimeFormat(intlLocaleTag(locale), {
      dateStyle: "short",
      timeStyle: "short",
    }).format(date);
  }
}

export function formatDateOnly(
  iso: string | Date | null | undefined,
  options: { locale?: SupportedLocale; timeZone?: string } = {},
): string {
  if (!iso) return "—";
  const date = iso instanceof Date ? iso : new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const locale = options.locale ?? "vi";
  try {
    return new Intl.DateTimeFormat(intlLocaleTag(locale), {
      dateStyle: locale === "en" ? "medium" : "short",
      timeZone: options.timeZone || "Asia/Ho_Chi_Minh",
    }).format(date);
  } catch {
    return new Intl.DateTimeFormat(intlLocaleTag(locale), {
      dateStyle: locale === "en" ? "medium" : "short",
    }).format(date);
  }
}

export function formatNumber(
  value: number,
  locale: SupportedLocale = "vi",
  maximumFractionDigits = 2,
): string {
  return new Intl.NumberFormat(intlLocaleTag(locale), { maximumFractionDigits }).format(value);
}

export function formatPercent(
  value: number,
  locale: SupportedLocale = "vi",
  maximumFractionDigits = 1,
): string {
  return new Intl.NumberFormat(intlLocaleTag(locale), {
    style: "percent",
    maximumFractionDigits,
  }).format(value / 100);
}

export function formatBytes(
  bytes: number,
  options: { locale?: SupportedLocale } = {},
): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "0 B";
  const locale = options.locale ?? "vi";
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${formatNumber(kb, locale, 1)} KB`;
  const mb = kb / 1024;
  return `${formatNumber(mb, locale, 2)} MB`;
}

export function formatRelativeTime(
  iso: string | Date | null | undefined,
  options: { locale?: SupportedLocale; now?: Date } = {},
): string {
  if (!iso) return "—";
  const target = iso instanceof Date ? iso : new Date(iso);
  if (Number.isNaN(target.getTime())) return "—";
  const now = options.now ?? new Date();
  const diffSec = Math.round((target.getTime() - now.getTime()) / 1000);
  const absSec = Math.abs(diffSec);
  const rtf = new Intl.RelativeTimeFormat(intlLocaleTag(options.locale ?? "vi"), {
    numeric: "auto",
  });
  if (absSec < 60) return rtf.format(diffSec, "second");
  const diffMin = Math.round(diffSec / 60);
  if (Math.abs(diffMin) < 60) return rtf.format(diffMin, "minute");
  const diffHour = Math.round(diffMin / 60);
  if (Math.abs(diffHour) < 24) return rtf.format(diffHour, "hour");
  const diffDay = Math.round(diffHour / 24);
  return rtf.format(diffDay, "day");
}
