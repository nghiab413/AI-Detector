/**
 * Stitch Language Switcher - Language & Region Settings Tab:
 * - Radio cards for Vietnamese / English (live switching without reload)
 * - Timezone & first-day-of-week selectors
 * - Live Intl.* date & number formatting previews
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Info } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { getActiveLocale, setActiveLocale } from "../../i18n";
import { formatDateOnly, formatNumber, formatPercent } from "../../i18n/formatters";
import { ApiError, getMyProfile, updateProfilePreferences } from "../../lib/apiClient";
import { useAuth } from "../../lib/useAuth";
import { useToast } from "../ToastProvider";

export function LanguageRegionTab(): ReactNode {
  const { t } = useTranslation("profile");
  const { pushToast } = useToast();
  const { user, isAuthenticated } = useAuth();
  const queryClient = useQueryClient();

  const profileQuery = useQuery({
    queryKey: ["me", "profile"],
    queryFn: getMyProfile,
    enabled: isAuthenticated,
  });
  const profile = profileQuery.data;

  const activeLocale = getActiveLocale();
  const [timezone, setTimezone] = useState(profile?.timezone ?? user?.timezone ?? "Asia/Ho_Chi_Minh");
  const [weekStart, setWeekStart] = useState<"auto" | "monday" | "sunday">(
    profile?.week_start ?? user?.week_start ?? "auto",
  );

  useEffect(() => {
    if (!profile) return;
    if (profile.timezone) setTimezone(profile.timezone);
    if (profile.week_start) setWeekStart(profile.week_start);
  }, [profile]);

  const handleSelectLanguage = async (lang: "vi" | "en"): Promise<void> => {
    if (lang !== activeLocale) {
      await setActiveLocale(lang);
      if (isAuthenticated) {
        try {
          await updateProfilePreferences({ locale: lang });
          await queryClient.invalidateQueries({ queryKey: ["me", "profile"] });
        } catch {
          // Toast still reflects UI switch; persistence errors shouldn't trap user
        }
      }
      pushToast({
        variant: "success",
        title: t("languageSettings.savedToast"),
      });
    }
  };

  const handleTimezoneChange = async (nextTz: string): Promise<void> => {
    setTimezone(nextTz);
    if (!isAuthenticated) return;
    try {
      await updateProfilePreferences({ timezone: nextTz });
      await queryClient.invalidateQueries({ queryKey: ["me", "profile"] });
      pushToast({ variant: "success", title: t("languageSettings.regionSavedToast") });
    } catch (err: unknown) {
      pushToast({
        variant: "error",
        title: err instanceof ApiError ? err.message : t("profile.saveError"),
      });
    }
  };

  const handleWeekStartChange = async (nextWeek: "auto" | "monday" | "sunday"): Promise<void> => {
    setWeekStart(nextWeek);
    if (!isAuthenticated) return;
    try {
      await updateProfilePreferences({ week_start: nextWeek });
      await queryClient.invalidateQueries({ queryKey: ["me", "profile"] });
      pushToast({ variant: "success", title: t("languageSettings.regionSavedToast") });
    } catch (err: unknown) {
      pushToast({
        variant: "error",
        title: err instanceof ApiError ? err.message : t("profile.saveError"),
      });
    }
  };

  const sampleDate = formatDateOnly("2026-12-12T10:00:00Z", {
    locale: activeLocale,
    timeZone: timezone,
  });
  const sampleNumbers = `${formatNumber(1234.56, activeLocale)} · ${formatPercent(87.5, activeLocale)}`;

  return (
    <div className="flex flex-col gap-gutter-lg">
      {/* Interface Language Radio Cards */}
      <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
        <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
          {t("languageSettings.interfaceLanguage")}
        </h2>

        <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
          <label
            className={`flex cursor-pointer items-center justify-between gap-3 rounded-md p-4 transition-colors ${
              activeLocale === "vi"
                ? "border-2 border-light-primary bg-light-primary-container/30 dark:border-dark-primary dark:bg-dark-primary-container/30"
                : "border border-light-outline-variant bg-light-surface hover:border-light-primary dark:border-dark-outline-variant dark:bg-dark-surface"
            }`}
          >
            <div className="flex flex-col gap-0.5">
              <span className="font-label text-label-lg text-light-on-surface dark:text-dark-on-surface">
                {t("languageSettings.viTitle")}
              </span>
              <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("languageSettings.viDesc")}
              </span>
            </div>
            <input
              type="radio"
              name="ui-lang"
              value="vi"
              checked={activeLocale === "vi"}
              onChange={() => void handleSelectLanguage("vi")}
              className="text-light-primary focus:ring-light-primary dark:text-dark-primary"
            />
          </label>

          <label
            className={`flex cursor-pointer items-center justify-between gap-3 rounded-md p-4 transition-colors ${
              activeLocale === "en"
                ? "border-2 border-light-primary bg-light-primary-container/30 dark:border-dark-primary dark:bg-dark-primary-container/30"
                : "border border-light-outline-variant bg-light-surface hover:border-light-primary dark:border-dark-outline-variant dark:bg-dark-surface"
            }`}
          >
            <div className="flex flex-col gap-0.5">
              <span className="font-label text-label-lg text-light-on-surface dark:text-dark-on-surface">
                {t("languageSettings.enTitle")}
              </span>
              <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("languageSettings.enDesc")}
              </span>
            </div>
            <input
              type="radio"
              name="ui-lang"
              value="en"
              checked={activeLocale === "en"}
              onChange={() => void handleSelectLanguage("en")}
              className="text-light-primary focus:ring-light-primary dark:text-dark-primary"
            />
          </label>
        </div>

        <div
          role="note"
          className="flex items-start gap-gutter-sm rounded border border-info/20 bg-info-container px-4 py-3 text-on-info-container"
        >
          <Info className="mt-0.5 h-5 w-5 shrink-0 text-info" aria-hidden="true" />
          <span className="font-body text-body-md">{t("languageSettings.aiNote")}</span>
        </div>
      </section>

      {/* Regional Formats + Live Previews */}
      <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
        <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
          {t("languageSettings.regionTitle")}
        </h2>

        <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
              {t("languageSettings.timezone")}
            </span>
            <select
              value={timezone}
              onChange={(e) => void handleTimezoneChange(e.target.value)}
              className="rounded border border-light-outline-variant bg-light-surface px-3 py-2.5 font-body text-body-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
            >
              <option value="Asia/Ho_Chi_Minh">(UTC+07:00) Asia/Ho_Chi_Minh</option>
              <option value="UTC">(UTC+00:00) UTC</option>
              <option value="America/Los_Angeles">(UTC-08:00) America/Los_Angeles</option>
            </select>
          </label>

          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
              {t("languageSettings.weekStart")}
            </span>
            <select
              value={weekStart}
              onChange={(e) =>
                void handleWeekStartChange(e.target.value as "auto" | "monday" | "sunday")
              }
              className="rounded border border-light-outline-variant bg-light-surface px-3 py-2.5 font-body text-body-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
            >
              <option value="auto">{t("languageSettings.weekAuto")}</option>
              <option value="monday">{t("languageSettings.weekMonday")}</option>
              <option value="sunday">{t("languageSettings.weekSunday")}</option>
            </select>
          </label>
        </div>

        <div className="grid grid-cols-1 gap-gutter-md pt-2 sm:grid-cols-2">
          <div className="flex flex-col gap-1 rounded border border-light-outline-variant bg-light-surface-container-low p-4 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <span className="font-label text-label-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("languageSettings.datePreview")}
            </span>
            <span className="font-title text-title-md text-light-on-surface tabular-nums dark:text-dark-on-surface">
              {sampleDate}
            </span>
          </div>
          <div className="flex flex-col gap-1 rounded border border-light-outline-variant bg-light-surface-container-low p-4 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <span className="font-label text-label-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("languageSettings.numPreview")}
            </span>
            <span className="font-title text-title-md text-light-on-surface tabular-nums dark:text-dark-on-surface">
              {sampleNumbers}
            </span>
          </div>
        </div>
      </section>
    </div>
  );
}
