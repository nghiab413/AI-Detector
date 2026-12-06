/**
 * Stitch S02 - Security & Login Statistics Tab wired to live Phase 3 APIs:
 * - POST /api/v1/me/password
 * - GET /api/v1/me/security/stats?days=30
 * - GET /api/v1/me/security/login-activity
 * - GET /api/v1/me/sessions, DELETE /api/v1/me/sessions/{family_id}, POST /api/v1/auth/logout-all
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Laptop, LogOut } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { formatNumber } from "../../i18n/formatters";
import { formatDateTime } from "../../i18n/vi";
import {
  ApiError,
  changeMyPassword,
  getMyLoginActivity,
  getMyLoginStats,
  getMyProfile,
  getMySessions,
  logoutAllSessions,
  revokeMySession,
} from "../../lib/apiClient";
import { useAuth } from "../../lib/useAuth";
import { evaluatePasswordRules } from "../../pages/RegisterPage";
import { useToast } from "../ToastProvider";

const ACTIVITY_PAGE_SIZE = 10;

export function SecurityTab(): ReactNode {
  const { t, i18n } = useTranslation(["profile", "auth", "common"]);
  const { pushToast } = useToast();
  const { user, isAuthenticated } = useAuth();
  const hasPassword = user?.has_password ?? true;
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmNewPassword, setConfirmNewPassword] = useState("");
  const [changingPassword, setChangingPassword] = useState(false);

  const [methodFilter, setMethodFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [page, setPage] = useState(0);
  const [loggingOutAll, setLoggingOutAll] = useState(false);
  const [revokingFamilyId, setRevokingFamilyId] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const statsQuery = useQuery({
    queryKey: ["me", "security", "stats", 30],
    queryFn: () => getMyLoginStats(30),
    enabled: isAuthenticated,
  });

  const activityQuery = useQuery({
    queryKey: ["me", "security", "activity", methodFilter, statusFilter, page],
    queryFn: () =>
      getMyLoginActivity({
        method: methodFilter === "all" ? undefined : methodFilter,
        outcome: statusFilter === "all" ? undefined : statusFilter,
        limit: ACTIVITY_PAGE_SIZE,
        offset: page * ACTIVITY_PAGE_SIZE,
      }),
    enabled: isAuthenticated,
  });

  const sessionsQuery = useQuery({
    queryKey: ["me", "sessions"],
    queryFn: getMySessions,
    enabled: isAuthenticated,
  });

  const rules = evaluatePasswordRules(newPassword, confirmNewPassword);
  const filledBars =
    newPassword.length === 0 ? 0 : Math.max(1, Math.min(4, rules.score));
  const strengthLevel: "weak" | "medium" | "strong" =
    rules.score >= 4 && rules.minLen && rules.notCommon
      ? "strong"
      : rules.score >= 2
        ? "medium"
        : "weak";

  const handleChangePassword = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    if (hasPassword && !currentPassword) {
      setErrorMessage(t("security.missingCurrentPassword", { ns: "profile" }));
      return;
    }
    if (!rules.minLen) {
      setErrorMessage(t("register.invalidLength", { ns: "auth" }));
      return;
    }
    if (!rules.notCommon) {
      setErrorMessage(t("register.weakPassword", { ns: "auth" }));
      return;
    }
    if (!rules.matches) {
      setErrorMessage(t("register.mismatch", { ns: "auth" }));
      return;
    }
    setErrorMessage(null);
    setChangingPassword(true);
    try {
      await changeMyPassword(hasPassword ? currentPassword : null, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmNewPassword("");
      await Promise.all([
        getMyProfile(),
        queryClient.invalidateQueries({ queryKey: ["me", "sessions"] }),
        queryClient.invalidateQueries({ queryKey: ["me", "oauth"] }),
      ]);
      pushToast({
        variant: "success",
        title: t("security.passwordUpdatedToast", { ns: "profile" }),
      });
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof ApiError
          ? err.details[0]?.message || err.message
          : t("login.networkError", { ns: "auth" }),
      );
    } finally {
      setChangingPassword(false);
    }
  };

  const handleRevokeSession = async (familyId: string): Promise<void> => {
    setErrorMessage(null);
    setRevokingFamilyId(familyId);
    try {
      await revokeMySession(familyId);
      await queryClient.invalidateQueries({ queryKey: ["me", "sessions"] });
      pushToast({
        variant: "success",
        title: t("security.sessionRevokedToast", { ns: "profile" }),
      });
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof ApiError
          ? err.message
          : t("security.logoutAllError", { ns: "profile" }),
      );
    } finally {
      setRevokingFamilyId(null);
    }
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

  const stats = statsQuery.data;
  const series = stats?.daily_series ?? [];
  const maxDailyCount = Math.max(
    1,
    ...series.map((bucket) => bucket.success + bucket.failed),
  );
  const activity = activityQuery.data;
  const activityItems = activity?.items ?? [];
  const activityTotal = activity?.total ?? 0;
  const rangeStart = activityItems.length > 0 ? page * ACTIVITY_PAGE_SIZE + 1 : 0;
  const rangeEnd = page * ACTIVITY_PAGE_SIZE + activityItems.length;
  const hasPrevPage = page > 0;
  const hasNextPage = rangeEnd < activityTotal;
  const sessions = sessionsQuery.data?.items ?? [];
  const uiLocale = i18n.language === "en" ? "en" : "vi";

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

      {/* 1) Change / Set Password Card */}
      <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
        <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
          {hasPassword
            ? t("security.changePasswordTitle", { ns: "profile" })
            : t("security.setPasswordTitle", { ns: "profile" })}
        </h2>
        {!hasPassword && (
          <p className="rounded border border-info/20 bg-info-container px-3.5 py-2.5 font-body text-body-sm text-on-info-container">
            {t("security.setPasswordHint", { ns: "profile" })}
          </p>
        )}

        <form onSubmit={(e) => void handleChangePassword(e)} className="flex flex-col gap-gutter-md">
          <div
            className={`grid grid-cols-1 items-start gap-gutter-md ${
              hasPassword ? "md:grid-cols-3" : "md:grid-cols-2"
            }`}
          >
            {hasPassword && (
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
            )}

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
              disabled={changingPassword}
              className="rounded bg-light-primary px-4 py-2 font-label text-label-lg text-light-on-primary shadow-sm disabled:opacity-60 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              {changingPassword
                ? t("security.updatingPassword", { ns: "profile" })
                : hasPassword
                  ? t("security.updatePassword", { ns: "profile" })
                  : t("security.setPasswordBtn", { ns: "profile" })}
            </button>
          </div>
        </form>
      </section>

      {/* 2) Login Stats + 30-day SVG Chart + Filtered Activity Table */}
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
              {stats !== undefined ? formatNumber(stats.total_logins, uiLocale) : "—"}
            </span>
          </div>
          <div className="flex flex-col gap-1 rounded border border-light-outline-variant bg-light-surface-container-low p-4 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <span className="font-label text-label-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("security.failedLogins", { ns: "profile" })}
            </span>
            <span className="font-headline text-headline-lg text-error tabular-nums">
              {stats !== undefined ? formatNumber(stats.failed_logins, uiLocale) : "—"}
            </span>
          </div>
          <div className="flex flex-col gap-1 rounded border border-light-outline-variant bg-light-surface-container-low p-4 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <span className="font-label text-label-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("security.newDevices", { ns: "profile" })}
            </span>
            <span className="font-headline text-headline-lg text-warning tabular-nums">
              {stats !== undefined ? formatNumber(stats.unusual_logins, uiLocale) : "—"}
            </span>
          </div>
        </div>

        {/* 30-day Pure SVG Bar Chart (zero inline styles for strict CSP) */}
        <div className="flex flex-col gap-2 rounded border border-light-outline-variant bg-light-surface-container-low p-4 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
          <svg
            viewBox="0 0 300 80"
            preserveAspectRatio="none"
            role="img"
            aria-label={t("security.chartAria", { ns: "profile" })}
            className="h-20 w-full overflow-visible"
          >
            {(series.length > 0
              ? series.slice(-30)
              : Array.from({ length: 30 }, (_, idx) => ({
                  date: String(idx),
                  success: 0,
                  failed: 0,
                }))
            ).map((bucket, idx) => {
              const totalDay = bucket.success + bucket.failed;
              const barHeight =
                totalDay > 0 ? Math.max(8, Math.round((totalDay / maxDailyCount) * 76)) : 4;
              const barY = 80 - barHeight;
              const fillClass =
                totalDay === 0
                  ? "fill-light-outline-variant dark:fill-dark-outline-variant"
                  : bucket.failed > bucket.success
                    ? "fill-error"
                    : "fill-light-primary dark:fill-dark-primary";
              return (
                <rect
                  key={bucket.date}
                  x={idx * 10 + 1}
                  y={barY}
                  width={8}
                  height={barHeight}
                  rx={2}
                  className={fillClass}
                >
                  <title>{`${bucket.date}: ${bucket.success} / ${bucket.failed}`}</title>
                </rect>
              );
            })}
          </svg>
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
                onChange={(e) => {
                  setMethodFilter(e.target.value);
                  setPage(0);
                }}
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
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setPage(0);
                }}
                className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
              >
                <option value="all">{t("security.allStatuses", { ns: "profile" })}</option>
                <option value="success">{t("security.statusSuccess", { ns: "profile" })}</option>
                <option value="failed">{t("security.statusFailed", { ns: "profile" })}</option>
                <option value="locked">{t("security.statusLocked", { ns: "profile" })}</option>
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
                {activityItems.length === 0 ? (
                  <tr>
                    <td
                      colSpan={5}
                      className="px-4 py-6 text-center font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant"
                    >
                      {t("security.emptyActivity", { ns: "profile" })}
                    </td>
                  </tr>
                ) : (
                  activityItems.map((evt) => (
                    <tr
                      key={evt.id}
                      className="border-b border-light-outline-variant/60 last:border-b-0 dark:border-dark-outline-variant/60"
                    >
                      <td className="px-4 py-2.5 font-body text-body-sm text-light-on-surface tabular-nums dark:text-dark-on-surface">
                        {formatDateTime(evt.created_at)}
                      </td>
                      <td className="px-4 py-2.5 font-body text-body-sm text-light-on-surface dark:text-dark-on-surface">
                        {evt.method === "google"
                          ? t("security.methodGoogle", { ns: "profile" })
                          : evt.method === "facebook"
                            ? t("security.methodFacebook", { ns: "profile" })
                            : t("security.methodPassword", { ns: "profile" })}
                      </td>
                      <td className="px-4 py-2.5 font-body text-body-sm text-light-on-surface dark:text-dark-on-surface">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span>{evt.device_summary ?? evt.user_agent_short ?? "—"}</span>
                          {evt.is_new_device && (
                            <span className="rounded-full bg-warning-container px-2 py-0.5 font-label text-label-sm text-on-warning-container">
                              {t("security.newDeviceBadge", { ns: "profile" })}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-2.5 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                        {evt.region_approx ?? "—"}
                      </td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`inline-flex rounded-full px-2 py-0.5 font-label text-label-sm ${
                            evt.outcome === "success"
                              ? "bg-success-container text-on-success-container"
                              : evt.outcome === "locked"
                                ? "bg-warning-container text-on-warning-container"
                                : "bg-error-container text-on-error-container"
                          }`}
                        >
                          {evt.outcome === "success"
                            ? t("security.statusSuccess", { ns: "profile" })
                            : evt.outcome === "locked"
                              ? t("security.statusLocked", { ns: "profile" })
                              : t("security.statusFailed", { ns: "profile" })}
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {activityTotal > 0 && (
            <div className="flex items-center justify-between pt-1">
              <span className="font-body text-body-sm text-light-on-surface-variant tabular-nums dark:text-dark-on-surface-variant">
                {t("security.paginationRange", {
                  ns: "profile",
                  from: rangeStart,
                  to: rangeEnd,
                  total: activityTotal,
                })}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={!hasPrevPage}
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
                  className="rounded border border-light-outline-variant px-3 py-1 font-label text-label-md text-light-on-surface disabled:opacity-40 dark:border-dark-outline-variant dark:text-dark-on-surface"
                >
                  {t("security.paginationPrev", { ns: "profile" })}
                </button>
                <button
                  type="button"
                  disabled={!hasNextPage}
                  onClick={() => setPage((p) => p + 1)}
                  className="rounded border border-light-outline-variant px-3 py-1 font-label text-label-md text-light-on-surface disabled:opacity-40 dark:border-dark-outline-variant dark:text-dark-on-surface"
                >
                  {t("security.paginationNext", { ns: "profile" })}
                </button>
              </div>
            </div>
          )}
        </div>
      </section>

      {/* 3) Active Sessions Card */}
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

        {sessions.length === 0 ? (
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
        ) : (
          <ul className="divide-y divide-light-outline-variant/60 dark:divide-dark-outline-variant/60">
            {sessions.map((sess) => (
              <li
                key={sess.family_id}
                className="flex flex-wrap items-center justify-between gap-4 py-3 first:pt-1 last:pb-1"
              >
                <div className="flex items-center gap-3">
                  <Laptop
                    className="h-5 w-5 text-light-primary dark:text-dark-primary"
                    aria-hidden="true"
                  />
                  <div className="flex flex-col">
                    <span className="font-label text-label-lg text-light-on-surface dark:text-dark-on-surface">
                      {sess.device_summary ??
                        sess.user_agent_short ??
                        t("security.currentSession", { ns: "profile" })}
                    </span>
                    <span className="font-body text-body-sm text-light-on-surface-variant tabular-nums dark:text-dark-on-surface-variant">
                      {formatDateTime(sess.created_at)} · {t("security.sessionExpires", { ns: "profile" })}{" "}
                      {formatDateTime(sess.expires_at)}
                    </span>
                  </div>
                </div>
                {sess.is_current ? (
                  <span className="rounded-full bg-success-container px-2.5 py-0.5 font-label text-label-sm text-on-success-container">
                    {t("security.currentBadge", { ns: "profile" })}
                  </span>
                ) : (
                  <button
                    type="button"
                    disabled={revokingFamilyId === sess.family_id}
                    onClick={() => void handleRevokeSession(sess.family_id)}
                    className="rounded border border-light-outline-variant px-3 py-1 font-label text-label-md text-light-on-surface hover:bg-light-surface-container-low disabled:opacity-50 dark:border-dark-outline-variant dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
                  >
                    {t("security.sessionsRevokeBtn", { ns: "profile" })}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
