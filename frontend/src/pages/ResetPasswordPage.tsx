/**
 * Stitch S01 - Reset Password Page wired to POST /api/v1/auth/reset-password.
 */

import { AlertCircle, CheckCircle2, Eye, EyeOff, Link2Off, Lock, ShieldCheck } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import { AuthLayout } from "../components/AuthLayout";
import { ApiError, resetPassword } from "../lib/apiClient";
import { useAuth } from "../lib/useAuth";
import { evaluatePasswordRules } from "./RegisterPage";

export function ResetPasswordPage(): ReactNode {
  const { t } = useTranslation("auth");
  const { isAuthenticated } = useAuth();
  const [searchParams] = useSearchParams();

  const token = searchParams.get("token");
  const [tokenInvalid, setTokenInvalid] = useState(false);
  const isExpired = searchParams.get("status") === "expired" || !token || tokenInvalid;

  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [succeeded, setSucceeded] = useState(false);

  if (isAuthenticated) {
    return <Navigate to="/dashboard" replace />;
  }

  const rules = evaluatePasswordRules(password, confirmPassword);
  const filledBars =
    password.length === 0 ? 0 : Math.max(1, Math.min(4, rules.score));

  const strengthLevel: "weak" | "medium" | "strong" =
    rules.score >= 4 && rules.minLen && rules.notCommon
      ? "strong"
      : rules.score >= 2
        ? "medium"
        : "weak";

  const handleSubmit = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    if (!token) {
      setTokenInvalid(true);
      return;
    }
    if (!rules.minLen) {
      setErrorMessage(t("register.invalidLength"));
      return;
    }
    if (!rules.notCommon) {
      setErrorMessage(t("register.weakPassword"));
      return;
    }
    if (!rules.matches) {
      setErrorMessage(t("register.mismatch"));
      return;
    }
    setErrorMessage(null);
    setSubmitting(true);
    try {
      await resetPassword(token, password);
      setSucceeded(true);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        if (err.code === "INVALID_OR_EXPIRED_TOKEN" || err.status === 400 || err.status === 410) {
          setTokenInvalid(true);
        } else {
          setErrorMessage(err.details[0]?.message || err.message);
        }
      } else {
        setErrorMessage(t("login.networkError"));
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AuthLayout
      headline={t("brandPanel.reset.headline")}
      description={t("brandPanel.reset.description")}
    >
      <article className="flex flex-col gap-gutter-lg rounded-md border border-light-outline-variant bg-light-surface p-gutter-lg shadow-sm sm:p-gutter-xl dark:border-dark-outline-variant dark:bg-dark-surface">
        {isExpired ? (
          <div className="flex flex-col items-center gap-gutter-md py-4 text-center">
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-error-container text-error">
              <Link2Off className="h-6 w-6" aria-hidden="true" />
            </div>
            <div className="flex flex-col gap-gutter-xs">
              <h1 className="font-headline text-headline-md text-light-on-surface dark:text-dark-on-surface">
                {t("reset.expiredTitle")}
              </h1>
              <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("reset.expiredDesc")}
              </p>
            </div>
            <Link
              to="/forgot-password"
              className="inline-flex w-full items-center justify-center rounded bg-light-primary px-4 py-2.5 font-label text-label-lg text-light-on-primary shadow-sm hover:opacity-95 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              {t("reset.requestNewLink")}
            </Link>
          </div>
        ) : succeeded ? (
          <div className="flex flex-col items-center gap-gutter-md py-4 text-center">
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-success-container text-success">
              <CheckCircle2 className="h-6 w-6" aria-hidden="true" />
            </div>
            <div className="flex flex-col gap-gutter-xs">
              <h1 className="font-headline text-headline-md text-light-on-surface dark:text-dark-on-surface">
                {t("reset.successTitle")}
              </h1>
              <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("reset.successDesc")}
              </p>
            </div>
            <Link
              to="/login"
              className="inline-flex w-full items-center justify-center rounded bg-light-primary px-4 py-2.5 font-label text-label-lg text-light-on-primary shadow-sm hover:opacity-95 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              {t("reset.loginNow")}
            </Link>
          </div>
        ) : (
          <div className="flex flex-col gap-gutter-lg">
            <header className="flex flex-col gap-gutter-xs">
              <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
                {t("reset.title")}
              </h1>
              <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("reset.subtitle")}
              </p>
            </header>

            {errorMessage && (
              <div
                role="alert"
                className="flex items-start gap-gutter-sm rounded border border-error/20 bg-error-container px-4 py-3 text-on-error-container"
              >
                <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-error" aria-hidden="true" />
                <span className="font-body text-body-md">{errorMessage}</span>
              </div>
            )}

            <form onSubmit={(e) => void handleSubmit(e)} noValidate className="flex flex-col gap-gutter-md">
              <div className="flex flex-col gap-gutter-xs">
                <label
                  htmlFor="reset-new-password"
                  className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
                >
                  {t("reset.newPasswordLabel")}
                </label>
                <div className="relative flex items-center">
                  <Lock
                    className="pointer-events-none absolute left-3 h-4 w-4 text-light-on-surface-variant dark:text-dark-on-surface-variant"
                    aria-hidden="true"
                  />
                  <input
                    id="reset-new-password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="new-password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder={t("register.passwordPlaceholder")}
                    className="w-full rounded border border-light-outline-variant bg-light-surface py-2.5 pr-10 pl-10 font-body text-body-md text-light-on-surface focus:border-light-primary focus:ring-2 focus:ring-light-primary-container focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    aria-label={t("register.togglePasswordAria")}
                    className="absolute right-2 inline-flex h-8 w-8 items-center justify-center rounded text-light-on-surface-variant hover:bg-light-surface-container dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container"
                  >
                    {showPassword ? (
                      <EyeOff className="h-4 w-4" aria-hidden="true" />
                    ) : (
                      <Eye className="h-4 w-4" aria-hidden="true" />
                    )}
                  </button>
                </div>

                <div className="flex items-center justify-between pt-1">
                  <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                    {t("register.strengthTitle")}
                  </span>
                  {password.length > 0 && (
                    <span
                      className={`font-label text-label-md ${
                        strengthLevel === "strong"
                          ? "text-success"
                          : strengthLevel === "medium"
                            ? "text-warning"
                            : "text-error"
                      }`}
                    >
                      {strengthLevel === "strong"
                        ? t("register.strengthStrong")
                        : strengthLevel === "medium"
                          ? t("register.strengthMedium")
                          : t("register.strengthWeak")}
                    </span>
                  )}
                </div>
                <div className="grid grid-cols-4 gap-1.5" aria-hidden="true">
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

              <div className="flex flex-col gap-gutter-xs">
                <label
                  htmlFor="reset-confirm-password"
                  className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
                >
                  {t("reset.confirmPasswordLabel")}
                </label>
                <div className="relative flex items-center">
                  <ShieldCheck
                    className="pointer-events-none absolute left-3 h-4 w-4 text-light-on-surface-variant dark:text-dark-on-surface-variant"
                    aria-hidden="true"
                  />
                  <input
                    id="reset-confirm-password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="new-password"
                    required
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder={t("register.confirmPasswordPlaceholder")}
                    className="w-full rounded border border-light-outline-variant bg-light-surface py-2.5 pr-3 pl-10 font-body text-body-md text-light-on-surface focus:border-light-primary focus:ring-2 focus:ring-light-primary-container focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="inline-flex w-full items-center justify-center gap-gutter-sm rounded bg-light-primary px-4 py-2.5 font-label text-label-lg text-light-on-primary shadow-sm hover:opacity-95 disabled:opacity-60 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                <span>{submitting ? t("reset.submitting") : t("reset.submit")}</span>
              </button>
            </form>
          </div>
        )}
      </article>
    </AuthLayout>
  );
}
