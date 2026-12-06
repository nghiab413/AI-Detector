/**
 * Stitch S02 - Notifications Preferences Tab (syncs with Phase 7 notification settings).
 */

import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

export function NotificationsTab(): ReactNode {
  const { t } = useTranslation("profile");
  const [analysisDone, setAnalysisDone] = useState(true);
  const [reviewDecision, setReviewDecision] = useState(true);
  const [securityAlerts, setSecurityAlerts] = useState(true);

  return (
    <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
      <div className="flex flex-col gap-1">
        <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
          {t("notifications.title")}
        </h2>
        <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
          {t("notifications.subtitle")}
        </p>
      </div>

      <div className="flex flex-col divide-y divide-light-outline-variant dark:divide-dark-outline-variant">
        <label className="flex cursor-pointer items-center justify-between gap-4 py-3">
          <span className="font-body text-body-md text-light-on-surface dark:text-dark-on-surface">
            {t("notifications.analysisDone")}
          </span>
          <input
            type="checkbox"
            checked={analysisDone}
            onChange={(e) => setAnalysisDone(e.target.checked)}
            className="h-4 w-4 rounded-sm border-light-outline-variant text-light-primary focus:ring-light-primary dark:border-dark-outline-variant"
          />
        </label>

        <label className="flex cursor-pointer items-center justify-between gap-4 py-3">
          <span className="font-body text-body-md text-light-on-surface dark:text-dark-on-surface">
            {t("notifications.reviewDecision")}
          </span>
          <input
            type="checkbox"
            checked={reviewDecision}
            onChange={(e) => setReviewDecision(e.target.checked)}
            className="h-4 w-4 rounded-sm border-light-outline-variant text-light-primary focus:ring-light-primary dark:border-dark-outline-variant"
          />
        </label>

        <label className="flex cursor-pointer items-center justify-between gap-4 py-3">
          <span className="font-body text-body-md text-light-on-surface dark:text-dark-on-surface">
            {t("notifications.securityAlerts")}
          </span>
          <input
            type="checkbox"
            checked={securityAlerts}
            onChange={(e) => setSecurityAlerts(e.target.checked)}
            className="h-4 w-4 rounded-sm border-light-outline-variant text-light-primary focus:ring-light-primary dark:border-dark-outline-variant"
          />
        </label>
      </div>
    </section>
  );
}
