/**
 * Shared Notification & Email Digest Preferences Panel (Stitch S02 + S07).
 * Syncs live with `/api/v1/me/notifications/prefs`.
 * Security alerts toggle stays locked ON at all times cleanly.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { translateErrorCode } from "../../i18n/vi";
import { ApiError, getNotificationPrefs, updateNotificationPrefs } from "../../lib/apiClient";
import { useAuth } from "../../lib/useAuth";
import type { EmailMode, NotificationPrefsOut } from "../../schemas/api";
import { useToast } from "../ToastProvider";

type ToggleKey =
  | "analysis_completed"
  | "review_decided"
  | "submission_flagged"
  | "campaign_schedule"
  | "invites"
  | "large_document";

const TOGGLE_ROWS: ReadonlyArray<{
  key: ToggleKey;
  labelKey:
    | "prefs.analysisCompleted"
    | "prefs.reviewDecided"
    | "prefs.submissionFlagged"
    | "prefs.campaignSchedule"
    | "prefs.invites"
    | "prefs.largeDocument";
}> = [
  { key: "analysis_completed", labelKey: "prefs.analysisCompleted" },
  { key: "review_decided", labelKey: "prefs.reviewDecided" },
  { key: "submission_flagged", labelKey: "prefs.submissionFlagged" },
  { key: "campaign_schedule", labelKey: "prefs.campaignSchedule" },
  { key: "invites", labelKey: "prefs.invites" },
  { key: "large_document", labelKey: "prefs.largeDocument" },
];

export function NotificationPrefsPanel(): ReactNode {
  const { t } = useTranslation(["notifications", "errors"]);
  const { isAuthenticated } = useAuth();
  const { pushToast } = useToast();
  const queryClient = useQueryClient();

  const prefsQuery = useQuery({
    queryKey: ["notifications", "prefs"],
    queryFn: getNotificationPrefs,
    enabled: isAuthenticated,
    retry: false,
  });

  const mutation = useMutation({
    mutationFn: updateNotificationPrefs,
    onSuccess: (updated: NotificationPrefsOut) => {
      queryClient.setQueryData(["notifications", "prefs"], updated);
      pushToast({
        variant: "success",
        title: t("prefs.savedToast", { ns: "notifications" }),
      });
    },
    onError: (err: unknown) => {
      const msg =
        err instanceof ApiError
          ? translateErrorCode(err.code, err.message)
          : err instanceof Error
            ? err.message
            : t("unknown", { ns: "errors" });
      pushToast({ variant: "error", title: msg });
    },
  });

  const prefs = prefsQuery.data;

  return (
    <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
      <div className="flex flex-col gap-1">
        <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
          {t("prefs.title", { ns: "notifications" })}
        </h2>
        <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
          {t("prefs.subtitle", { ns: "notifications" })}
        </p>
      </div>

      {/* Email Delivery Mode */}
      <fieldset disabled={prefsQuery.isLoading || mutation.isPending} className="space-y-2">
        <legend className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
          {t("prefs.modeLabel", { ns: "notifications" })}
        </legend>
        <div className="grid gap-2">
          {(["immediate", "daily_digest", "off"] as const).map((mode: EmailMode) => {
            const checked = (prefs?.email_mode ?? "immediate") === mode;
            return (
              <label
                key={mode}
                className={`flex cursor-pointer items-center gap-3 rounded border px-3.5 py-2.5 transition ${
                  checked
                    ? "border-light-primary bg-light-primary-container/20 dark:border-dark-primary dark:bg-dark-primary-container/20"
                    : "border-light-outline-variant hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:hover:bg-dark-surface-container-low"
                }`}
              >
                <input
                  type="radio"
                  name="email-delivery-mode"
                  value={mode}
                  checked={checked}
                  onChange={() => mutation.mutate({ email_mode: mode })}
                  className="h-4 w-4 text-light-primary focus:ring-light-primary"
                />
                <span className="font-body text-body-sm text-light-on-surface dark:text-dark-on-surface">
                  {t(`prefs.modes.${mode}`, { ns: "notifications" })}
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>

      {/* Per-event Toggles */}
      <div className="space-y-1">
        <h3 className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
          {t("prefs.categoriesTitle", { ns: "notifications" })}
        </h3>
        <div className="flex flex-col divide-y divide-light-outline-variant dark:divide-dark-outline-variant">
          {TOGGLE_ROWS.map((row) => {
            const checked = prefs ? prefs[row.key] : true;
            return (
              <label
                key={row.key}
                className="flex cursor-pointer items-center justify-between gap-4 py-3"
              >
                <span className="font-body text-body-sm text-light-on-surface dark:text-dark-on-surface">
                  {t(row.labelKey, { ns: "notifications" })}
                </span>
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={!prefs || mutation.isPending}
                  onChange={(e) => mutation.mutate({ [row.key]: e.target.checked })}
                  className="h-4 w-4 rounded-sm border-light-outline-variant text-light-primary focus:ring-light-primary dark:border-dark-outline-variant"
                />
              </label>
            );
          })}

          <label className="flex cursor-not-allowed items-center justify-between gap-4 py-3 opacity-80">
            <span className="flex items-center gap-2 font-body text-body-sm text-light-on-surface dark:text-dark-on-surface">
              <Lock
                className="h-3.5 w-3.5 text-light-primary dark:text-dark-primary"
                aria-hidden="true"
              />
              <span>{t("prefs.securityAlerts", { ns: "notifications" })}</span>
            </span>
            <input
              type="checkbox"
              checked
              disabled
              readOnly
              className="h-4 w-4 rounded-sm border-light-outline-variant text-light-primary"
            />
          </label>
        </div>
      </div>
    </section>
  );
}
