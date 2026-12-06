/**
 * Stitch S02 - Security & Login Statistics Tab:
 * - Change Password card (Phase 3 endpoint)
 * - 30-Day Login Stats KPIs + Chart + Recent Login Activity Table (Phase 3 endpoint, zero fake metrics)
 * - Active Sessions card wired to live POST /api/v1/auth/logout-all
 */

import { useQueryClient } from "@tanstack/react-query";
import { Laptop, LogOut } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { ApiError, logoutAllSessions } from "../../lib/apiClient";
import { evaluatePasswordRules } from "../../pages/RegisterPage";
import { useToast } from "../ToastProvider";

export function SecurityTab(): ReactNode {
  const { t } = useTranslation(["profile", "auth", "common"]);
  const { pushToast } = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmNewPassword, setConfirmNewPassword] = useState("");
  const [methodFilter, setMethodFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [loggingOutAll, setLoggingOutAll] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const rules = evaluatePasswordRules(newPassword, confirmNewPassword);
  const filledBars =
    newPassword.length === 0 ? 0 : Math.max(1, Math.min(4, rules.score));
  const strengthLevel: "weak" | "medium" | "strong" =
    rules.score >= 4 && rules.minLen && rules.notCommon
      ? "strong"
      : rules.score >= 2
        ? "medium"
        : "weak";

  const handleChangePassword = (e: FormEvent): void => {
    e.preventDefault();
    if (!currentPassword || !rules.minLen || !rules.matches) {
      setErrorMessage(t("register.mismatch", { ns: "auth" }));
      return;
    }
    setErrorMessage(null);
    pushToast({
      variant: "info",
      title: t("security.changePasswordPhaseNotice", { ns: "profile" }),
    });
  };

  const handleLogoutAll = async (): Promise<void> => {
    setErrorMessage(null);
    setLoggingOutAll(true);
    try {
      await logoutAllSessions();
      queryClient.clear();
      navigate("/login", { replace: true });
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof ApiError
          ? err.message
          : t("security.logoutAllError", { ns: "profile" }),
      );
    } finally {
      setLoggingOutAll(false);
    }
  };

  return (
    <div className="flex flex-col gap-gutter-lg">
      {errorMessage && (
        <div
          role="alert"
          className="rounded border border-error/20 bg-error-container px-4 py-3 font-body text-body-md text-on-error-container"
        >
          {errorMessage}
        </div>
      )}

      {/* 1) Change Password Card */}
      <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
        <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
          {t("security.changePasswordTitle", { ns: "profile" })}
        </h2>

        <form onSubmit={handleChangePassword} className="flex flex-col gap-gutter-md">
          <div className="grid grid-cols-1 items-start gap-gutter-md md:grid-cols-3">
            <label className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                {t("security.currentPassword", { ns: "profile" })}
              </span>
              <input
                type="password"
                autoComplete="current-password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
              />
            </label>

            <div className="flex flex-col gap-gutter-xs">
              <label
                htmlFor="sec-new-password"
                className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
              >
                {t("security.newPassword", { ns: "profile" })}
              </label>
              <input
                id="sec-new-password"
                type="password"
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
              />
              <div className="grid grid-cols-4 gap-1 pt-1" aria-hidden="true">
                {[0, 1, 2, 3].map((idx) => (
                  <div
                    key={idx}
                    className={`h-1.5 rounded-full ${
                      idx < filledBars
                        ? strengthLevel === "strong"
                          ? "bg-success"
                          : strengthLevel === "medium"
                            ? "bg-warning"
                            : "bg-error"
                        : "bg-light-surface-container-high dark:bg-dark-surface-container-high"
                    }`}
                  />
                ))}
              </div>
            </div>

            <label className="flex flex-col gap-gutter-xs">
              <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                {t("security.confirmNewPassword", { ns: "profile" })}
              </span>
              <input
                type="password"
                autoComplete="new-password"
                value={confirmNewPassword}
                onChange={(e) => setConfirmNewPassword(e.target.value)}
                className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
              />
            </label>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              className="rounded bg-light-primary px-4 py-2 font-label text-label-lg text-light-on-primary shadow-sm dark:bg-dark-primary dark:text-dark-on-primary"
            >
              {t("security.updatePassword", { ns: "profile" })}
            </button>
          </div>
        </form>
      </section>

      {/* 2) Login Stats + 30-day Chart + Activity Table (Phase 3 pending, no fake data) */}
      <section className="flex flex-col gap-gutter-lg rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
            {t("security.statsTitle", { ns: "profile" })}
          </h2>
          <span className="rounded-full bg-info-container px-2.5 py-0.5 font-label text-label-sm text-on-info-container">
            {t("security.statsPhaseBadge", { ns: "profile" })}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-3">
          <div className="flex flex-col gap-1 rounded border border-light-outline-variant bg-light-surface-container-low p-4 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <span className="font-label text-label-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("security.totalLogins", { ns: "profile" })}
            </span>
            <span className="font-headline text-headline-lg text-light-on-surface tabular-nums dark:text-dark-on-surface">
              —
            </span>
          </div>
          <div className="flex flex-col gap-1 rounded border border-light-outline-variant bg-light-surface-container-low p-4 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <span className="font-label text-label-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("security.failedLogins", { ns: "profile" })}
            </span>
            <span className="font-headline text-headline-lg text-error tabular-nums">—</span>
          </div>
          <div className="flex flex-col gap-1 rounded border border-light-outline-variant bg-light-surface-container-low p-4 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <span className="font-label text-label-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("security.newDevices", { ns: "profile" })}
            </span>
            <span className="font-headline text-headline-lg text-warning tabular-nums">—</span>
          </div>
        </div>

        {/* 30-day Bar Chart Baseline */}
        <div className="flex flex-col gap-2 rounded border border-light-outline-variant bg-light-surface-container-low p-4 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
          <div
            className="flex h-20 items-end gap-1"
            role="img"
            aria-label={t("security.chartAria", { ns: "profile" })}
          >
            {Array.from({ length: 30 }).map((_, idx) => (
              <div
                key={idx}
                className="h-2 flex-1 rounded-t-sm bg-light-outline-variant dark:bg-dark-outline-variant"
              />
            ))}
          </div>
          <div className="flex items-center justify-between font-body text-body-sm text-light-on-surface-variant tabular-nums dark:text-dark-on-surface-variant">
            <span>{t("security.range30Days", { ns: "profile" })}</span>
            <span>{t("security.today", { ns: "profile" })}</span>
          </div>
        </div>

        {/* Activity Table */}
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h3 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
              {t("security.recentActivityTitle", { ns: "profile" })}
            </h3>
            <div className="flex items-center gap-2">
              <select
                aria-label={t("security.colMethod", { ns: "profile" })}
                value={methodFilter}
                onChange={(e) => setMethodFilter(e.target.value)}
                className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
              >
                <option value="all">{t("security.allMethods", { ns: "profile" })}</option>
                <option value="password">{t("security.methodPassword", { ns: "profile" })}</option>
                <option value="google">{t("security.methodGoogle", { ns: "profile" })}</option>
                <option value="facebook">{t("security.methodFacebook", { ns: "profile" })}</option>
              </select>
              <select
                aria-label={t("security.colStatus", { ns: "profile" })}
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
              >
                <option value="all">{t("security.allStatuses", { ns: "profile" })}</option>
                <option value="success">{t("security.statusSuccess", { ns: "profile" })}</option>
                <option value="failed">{t("security.statusFailed", { ns: "profile" })}</option>
              </select>
            </div>
          </div>

          <div className="overflow-x-auto rounded border border-light-outline-variant dark:border-dark-outline-variant">
            <table className="w-full border-collapse text-left">
              <thead className="border-b border-light-outline-variant bg-light-surface-container-low font-label text-label-md text-light-on-surface-variant dark:border-dark-outline-variant dark:bg-dark-surface-container-low dark:text-dark-on-surface-variant">
                <tr>
                  <th className="px-4 py-2.5">{t("security.colTime", { ns: "profile" })}</th>
                  <th className="px-4 py-2.5">{t("security.colMethod", { ns: "profile" })}</th>
                  <th className="px-4 py-2.5">{t("security.colDevice", { ns: "profile" })}</th>
                  <th className="px-4 py-2.5">{t("security.colRegion", { ns: "profile" })}</th>
                  <th className="px-4 py-2.5">{t("security.colStatus", { ns: "profile" })}</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td
                    colSpan={5}
                    className="px-4 py-6 text-center font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant"
                  >
                    {t("security.emptyActivity", { ns: "profile" })}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </section>

      {/* 3) Active Sessions Card (Connected to live /api/v1/auth/logout-all) */}
      <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
            {t("security.sessionsTitle", { ns: "profile" })}
          </h2>
          <button
            type="button"
            disabled={loggingOutAll}
            onClick={() => void handleLogoutAll()}
            className="inline-flex items-center gap-1.5 rounded border border-error px-3.5 py-1.5 font-label text-label-md text-error transition-colors hover:bg-error-container disabled:opacity-50"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
            <span>
              {loggingOutAll
                ? t("security.loggingOutAll", { ns: "profile" })
                : t("security.logoutAll", { ns: "profile" })}
            </span>
          </button>
        </div>

        <div className="flex items-center justify-between gap-4 py-2">
          <div className="flex items-center gap-3">
            <Laptop
              className="h-5 w-5 text-light-primary dark:text-dark-primary"
              aria-hidden="true"
            />
            <div className="flex flex-col">
              <span className="font-label text-label-lg text-light-on-surface dark:text-dark-on-surface">
                {t("security.currentSession", { ns: "profile" })}
              </span>
              <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("security.sessionActiveMeta", { ns: "profile" })}
              </span>
            </div>
          </div>
          <span className="rounded-full bg-success-container px-2.5 py-0.5 font-label text-label-sm text-on-success-container">
            {t("security.currentBadge", { ns: "profile" })}
          </span>
        </div>
      </section>
    </div>
  );
}
