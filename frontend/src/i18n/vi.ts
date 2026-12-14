/**
 * Locale-aware helpers delegating to the active i18next instance and Intl.* formatters.
 * Maintained as a clean adapter so existing callers automatically switch between `vi` and `en`.
 */

import {
  formatBytes as intlFormatBytes,
  formatDateTime as intlFormatDateTime,
} from "./formatters";
import i18n, { getActiveLocale } from "./index";

export function getDisclaimerFallback(): string {
  return i18n.t("disclaimerFallback", { ns: "analysis" });
}

export function getSuggestedChatQuestions(): readonly string[] {
  return [
    i18n.t("chat.suggested.q1", { ns: "analysis" }),
    i18n.t("chat.suggested.q2", { ns: "analysis" }),
    i18n.t("chat.suggested.q3", { ns: "analysis" }),
    i18n.t("chat.suggested.q4", { ns: "analysis" }),
  ];
}

export function translateErrorCode(code: string | undefined, fallback?: string): string {
  if (code) {
    const key = `codes.${code}`;
    if (i18n.exists(key, { ns: "errors" })) {
      return i18n.t(key as never, { ns: "errors" });
    }
  }
  return fallback || i18n.t("unknown", { ns: "errors" });
}

export function formatCategory(category: "image" | "pdf" | "docx"): string {
  return i18n.t(`categories.${category}`, { ns: "analysis" });
}

export function formatAnalysisStatus(status: "queued" | "running" | "done" | "failed"): string {
  return i18n.t(`status.${status}`, { ns: "analysis" });
}

export function formatVerdictLevel(level: "low" | "medium" | "high"): string {
  return i18n.t(`verdict.${level}`, { ns: "analysis" });
}

export function formatAxis(axis: "ai"): string {
  return i18n.t(`axis.${axis}`, { ns: "analysis" });
}

export function formatPriority(priority: "low" | "medium" | "high"): string {
  return i18n.t(`priority.${priority}`, { ns: "analysis" });
}

export function formatDateTime(
  iso: string | null | undefined,
  timeZone?: string,
): string {
  return intlFormatDateTime(iso, { locale: getActiveLocale(), timeZone });
}

export function formatBytes(bytes: number): string {
  return intlFormatBytes(bytes, { locale: getActiveLocale() });
}
