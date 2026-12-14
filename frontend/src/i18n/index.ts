/**
 * Self-hosted i18next configuration supporting `vi` (default) and `en`.
 * Zero external CDN calls; strictly whitelists locale codes and syncs `<html lang>`.
 */

import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import type { SupportedLocale } from "./formatters";

export type { SupportedLocale };
import enAdmin from "./locales/en/admin.json";
import enAnalysis from "./locales/en/analysis.json";
import enAuth from "./locales/en/auth.json";
import enCalendar from "./locales/en/calendar.json";
import enCampaign from "./locales/en/campaign.json";
import enCommon from "./locales/en/common.json";
import enDashboard from "./locales/en/dashboard.json";
import enDeveloper from "./locales/en/developer.json";
import enDocuments from "./locales/en/documents.json";
import enErrors from "./locales/en/errors.json";
import enNotifications from "./locales/en/notifications.json";
import enProfile from "./locales/en/profile.json";
import enReview from "./locales/en/review.json";
import enUpload from "./locales/en/upload.json";
import enWorkspace from "./locales/en/workspace.json";
import viAdmin from "./locales/vi/admin.json";
import viAnalysis from "./locales/vi/analysis.json";
import viAuth from "./locales/vi/auth.json";
import viCalendar from "./locales/vi/calendar.json";
import viCampaign from "./locales/vi/campaign.json";
import viCommon from "./locales/vi/common.json";
import viDashboard from "./locales/vi/dashboard.json";
import viDeveloper from "./locales/vi/developer.json";
import viDocuments from "./locales/vi/documents.json";
import viErrors from "./locales/vi/errors.json";
import viNotifications from "./locales/vi/notifications.json";
import viProfile from "./locales/vi/profile.json";
import viReview from "./locales/vi/review.json";
import viUpload from "./locales/vi/upload.json";
import viWorkspace from "./locales/vi/workspace.json";

export const SUPPORTED_LOCALES = ["vi", "en"] as const;
const LOCALE_STORAGE_KEY = "aidetector_locale";

export function normalizeLocale(raw: string | null | undefined): SupportedLocale | null {
  if (!raw || typeof raw !== "string") return null;
  const base = raw.trim().toLowerCase().split(/[-_]/)[0];
  if (base === "vi" || base === "en") {
    return base;
  }
  return null;
}

function readStoredLocale(): SupportedLocale | null {
  if (typeof window === "undefined") return null;
  try {
    return normalizeLocale(window.localStorage.getItem(LOCALE_STORAGE_KEY));
  } catch {
    return null;
  }
}

function detectBrowserLocale(): SupportedLocale {
  if (typeof navigator !== "undefined") {
    if (/jsdom/i.test(navigator.userAgent)) {
      return "vi";
    }
    const langs = navigator.languages?.length ? navigator.languages : [navigator.language];
    for (const lang of langs) {
      const normalized = normalizeLocale(lang);
      if (normalized) return normalized;
    }
  }
  return "vi";
}

function applyDocumentLang(locale: SupportedLocale): void {
  if (typeof document !== "undefined") {
    document.documentElement.lang = locale;
  }
}

const initialLocale: SupportedLocale = readStoredLocale() ?? detectBrowserLocale();

const resources = {
  vi: {
    common: viCommon,
    admin: viAdmin,
    auth: viAuth,
    profile: viProfile,
    analysis: viAnalysis,
    dashboard: viDashboard,
    developer: viDeveloper,
    upload: viUpload,
    errors: viErrors,
    workspace: viWorkspace,
    campaign: viCampaign,
    calendar: viCalendar,
    documents: viDocuments,
    notifications: viNotifications,
    review: viReview,
  },
  en: {
    common: enCommon,
    admin: enAdmin,
    auth: enAuth,
    profile: enProfile,
    analysis: enAnalysis,
    dashboard: enDashboard,
    developer: enDeveloper,
    upload: enUpload,
    errors: enErrors,
    workspace: enWorkspace,
    campaign: enCampaign,
    calendar: enCalendar,
    documents: enDocuments,
    notifications: enNotifications,
    review: enReview,
  },
} as const;

void i18n.use(initReactI18next).init({
  resources,
  lng: initialLocale,
  fallbackLng: "vi",
  defaultNS: "common",
  ns: [
    "common",
    "admin",
    "auth",
    "profile",
    "analysis",
    "dashboard",
    "developer",
    "upload",
    "errors",
    "workspace",
    "campaign",
    "calendar",
    "documents",
    "notifications",
    "review",
  ],
  interpolation: {
    escapeValue: true,
  },
  react: {
    useSuspense: false,
  },
});

applyDocumentLang(initialLocale);

export function getActiveLocale(): SupportedLocale {
  return normalizeLocale(i18n.resolvedLanguage ?? i18n.language) ?? "vi";
}

/** Explicitly switch UI language and persist `"vi" | "en"` in localStorage. */
export async function setActiveLocale(next: SupportedLocale): Promise<void> {
  const safe = normalizeLocale(next) ?? "vi";
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(LOCALE_STORAGE_KEY, safe);
    } catch {
      // Ignore storage failures in restricted contexts.
    }
  }
  applyDocumentLang(safe);
  await i18n.changeLanguage(safe);
}

/** Sync UI language from authenticated user profile without touching localStorage. */
export async function syncLocaleFromUser(userLocale: string | null | undefined): Promise<void> {
  const stored = readStoredLocale();
  if (stored) {
    applyDocumentLang(stored);
    if (getActiveLocale() !== stored) {
      await i18n.changeLanguage(stored);
    }
    return;
  }
  const normalized = normalizeLocale(userLocale);
  if (normalized && getActiveLocale() !== normalized) {
    applyDocumentLang(normalized);
    await i18n.changeLanguage(normalized);
  }
}

export default i18n;
