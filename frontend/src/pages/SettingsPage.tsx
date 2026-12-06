/**
 * Stitch S02 - Account Profile, Security, Linked Accounts, Language & Region, and Notifications.
 * Connects live Phase 2 APIs (logout-all, delete account) and surfaces Phase 3-4 UIs transparently.
 */

import { Info } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { LanguageRegionTab } from "../components/profile/LanguageRegionTab";
import { LinkedAccountsTab } from "../components/profile/LinkedAccountsTab";
import { NotificationsTab } from "../components/profile/NotificationsTab";
import { ProfileTab } from "../components/profile/ProfileTab";
import { SecurityTab } from "../components/profile/SecurityTab";
import { useAuth } from "../lib/useAuth";

type SettingsTabKey = "profile" | "security" | "linked" | "language" | "notifications";

const TABS: readonly {
  key: SettingsTabKey;
  labelKey:
    | "tabs.profile"
    | "tabs.security"
    | "tabs.linked"
    | "tabs.language"
    | "tabs.notifications";
}[] = [
  { key: "profile", labelKey: "tabs.profile" },
  { key: "security", labelKey: "tabs.security" },
  { key: "linked", labelKey: "tabs.linked" },
  { key: "language", labelKey: "tabs.language" },
  { key: "notifications", labelKey: "tabs.notifications" },
];

export function SettingsPage(): ReactNode {
  const { t } = useTranslation("profile");
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const rawTab = searchParams.get("tab") as SettingsTabKey | null;
  const activeTab: SettingsTabKey =
    rawTab && TABS.some((tab) => tab.key === rawTab) ? rawTab : "profile";

  const selectTab = (key: SettingsTabKey): void => {
    setSearchParams({ tab: key }, { replace: true });
  };

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-gutter-lg pb-12">
      <header className="flex flex-col gap-1">
        <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
          {t("breadcrumb")}
        </span>
        <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
          {t("title")}
        </h1>
        <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
          {t("subtitle")}
        </p>
      </header>

      <div
        role="note"
        className="flex items-start gap-gutter-sm rounded border border-info/20 bg-info-container px-4 py-3 text-on-info-container"
      >
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-info" aria-hidden="true" />
        <p className="font-body text-body-sm">{t("phaseHintBanner")}</p>
      </div>

      {/* Tabs */}
      <nav
        aria-label={t("tabs.ariaLabel")}
        className="flex flex-wrap items-center gap-2 border-b border-light-outline-variant pb-3 dark:border-dark-outline-variant"
      >
        {TABS.map((tab) => {
          const isActive = activeTab === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              aria-current={isActive ? "page" : undefined}
              onClick={() => selectTab(tab.key)}
              className={`rounded px-3.5 py-2 font-label text-label-lg transition-colors ${
                isActive
                  ? "bg-light-primary text-light-on-primary shadow-xs dark:bg-dark-primary dark:text-dark-on-primary"
                  : "text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
              }`}
            >
              {t(tab.labelKey)}
            </button>
          );
        })}
      </nav>

      {activeTab === "profile" && <ProfileTab user={user} />}
      {activeTab === "security" && <SecurityTab />}
      {activeTab === "linked" && <LinkedAccountsTab user={user} />}
      {activeTab === "language" && <LanguageRegionTab />}
      {activeTab === "notifications" && <NotificationsTab />}
    </div>
  );
}
