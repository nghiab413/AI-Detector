/**
 * Stitch S01 - Login Page with strict validation, generic auth error,
 * rate-limit warning, password visibility toggle, and OAuth Phase 4 entrypoints.
 */

import { AlertCircle, Eye, EyeOff, Loader2, Lock, LockKeyhole, LogIn, Mail } from "lucide-react";
import { type FormEvent, type KeyboardEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { AuthLayout } from "../components/AuthLayout";
import {
  ApiError,
  buildOAuthStartUrl,
  loginUser,
  redirectToExternalUrl,
} from "../lib/apiClient";
import { useAuth } from "../lib/useAuth";

interface LocationState {
  from?: string;
}

export function LoginPage(): ReactNode {
  const { t, i18n } = useTranslation(["auth", "common"]);
  const { isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const fromPath = (location.state as LocationState | null)?.from || "/dashboard";

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [capsLockOn, setCapsLockOn] = useState(false);
  const [rememberDevice, setRememberDevice] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isRateLimited, setIsRateLimited] = useState(false);

  if (isAuthenticated) {
    return <Navigate to={fromPath} replace />;
  }

  const handleSubmit = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setIsRateLimited(false);
      setErrorMessage(t("login.invalidEmail", { ns: "auth" }));
      return;
    }
    if (!password) {
      setIsRateLimited(false);
      setErrorMessage(t("login.missingPassword", { ns: "auth" }));
      return;
    }

    setErrorMessage(null);
    setIsRateLimited(false);
    setSubmitting(true);
    try {
      await loginUser(trimmedEmail, password, rememberDevice);
      navigate(fromPath, { replace: true });
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        if (err.status === 429 && err.retryAfter) {
          setIsRateLimited(true);
          setErrorMessage(
            t("login.rateLimited", {
              ns: "auth",
              message: err.message,
              seconds: err.retryAfter,
            }),
          );
        } else {
          setErrorMessage(err.message);
        }
      } else {
        setErrorMessage(t("login.networkError", { ns: "auth" }));
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleOAuthStart = (provider: "google" | "facebook"): void => {
    const startUrl = buildOAuthStartUrl(provider, {
      next: fromPath,
      locale: i18n.language,
    });
    redirectToExternalUrl(startUrl);
  };

  return (
    <AuthLayout
      headline={t("brandPanel.login.headline", { ns: "auth" })}
      description={t("brandPanel.login.description", { ns: "auth" })}
      showFeatureCards
    >
      <article className="flex flex-col gap-gutter-lg rounded-md border border-light-outline-variant bg-light-surface p-gutter-lg shadow-sm sm:p-gutter-xl dark:border-dark-outline-variant dark:bg-dark-surface">
        <header className="flex flex-col gap-gutter-xs">
          <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
            {t("login.title", { ns: "auth" })}
          </h1>
          <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("login.subtitle", { ns: "auth" })}
          </p>
        </header>

        {errorMessage && (
          <div
            role="alert"
            className={`flex items-start gap-gutter-sm rounded border px-4 py-3 ${
              isRateLimited
                ? "border-warning/20 bg-warning-container text-on-warning-container"
                : "border-error/20 bg-error-container text-on-error-container"
            }`}
          >
            {isRateLimited ? (
              <LockKeyhole className="mt-0.5 h-5 w-5 shrink-0 text-warning" aria-hidden="true" />
            ) : (
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-error" aria-hidden="true" />
            )}
            <span className="font-body text-body-md">{errorMessage}</span>
          </div>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} noValidate className="flex flex-col gap-gutter-md">
          <div className="flex flex-col gap-gutter-xs">
            <label
              htmlFor="login-email"
              className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
            >
              {t("login.emailLabel", { ns: "auth" })}
            </label>
            <div className="relative flex items-center">
              <Mail
                className="pointer-events-none absolute left-3 h-4 w-4 text-light-on-surface-variant dark:text-dark-on-surface-variant"
                aria-hidden="true"
              />
              <input
                id="login-email"
                name="email"
                type="email"
                inputMode="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder={t("login.emailPlaceholder", { ns: "auth" })}
                className="w-full rounded border border-light-outline-variant bg-light-surface py-2.5 pr-3 pl-10 font-body text-body-md text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:ring-2 focus:ring-light-primary-container focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:placeholder:text-dark-on-surface-variant dark:focus:border-dark-primary dark:focus:ring-dark-primary-container"
              />
            </div>
          </div>

          <div className="flex flex-col gap-gutter-xs">
            <div className="flex items-center justify-between">
              <label
                htmlFor="login-password"
                className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
              >
                {t("login.passwordLabel", { ns: "auth" })}
              </label>
              <Link
                to="/forgot-password"
                className="font-label text-label-md text-light-primary hover:underline dark:text-dark-primary"
              >
                {t("login.forgotPassword", { ns: "auth" })}
              </Link>
            </div>
            <div className="relative flex items-center">
              <Lock
                className="pointer-events-none absolute left-3 h-4 w-4 text-light-on-surface-variant dark:text-dark-on-surface-variant"
                aria-hidden="true"
              />
              <input
                id="login-password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                onKeyUp={(e: KeyboardEvent<HTMLInputElement>) =>
                  setCapsLockOn(e.getModifierState("CapsLock"))
                }
                onBlur={() => setCapsLockOn(false)}
                placeholder={t("login.passwordPlaceholder", { ns: "auth" })}
                className="w-full rounded border border-light-outline-variant bg-light-surface py-2.5 pr-10 pl-10 font-body text-body-md text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:ring-2 focus:ring-light-primary-container focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:placeholder:text-dark-on-surface-variant dark:focus:border-dark-primary dark:focus:ring-dark-primary-container"
              />
              <button
                type="button"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={t("login.togglePasswordAria", { ns: "auth" })}
                className="absolute right-2 inline-flex h-8 w-8 items-center justify-center rounded text-light-on-surface-variant hover:bg-light-surface-container dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container"
              >
                {showPassword ? (
                  <EyeOff className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Eye className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
            </div>
            {capsLockOn && (
              <p className="font-body text-body-sm text-warning">
                {t("login.capsLockWarning", { ns: "auth" })}
              </p>
            )}
          </div>

          <label className="flex cursor-pointer items-center gap-gutter-sm select-none">
            <input
              type="checkbox"
              checked={rememberDevice}
              onChange={(e) => setRememberDevice(e.target.checked)}
              className="h-4 w-4 rounded-sm border-light-outline-variant text-light-primary focus:ring-light-primary dark:border-dark-outline-variant dark:text-dark-primary"
            />
            <span className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("login.rememberDevice", { ns: "auth" })}
            </span>
          </label>

          <button
            type="submit"
            disabled={submitting}
            className="inline-flex w-full items-center justify-center gap-gutter-sm rounded bg-light-primary px-4 py-2.5 font-label text-label-lg text-light-on-primary shadow-sm transition-opacity hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-60 dark:bg-dark-primary dark:text-dark-on-primary"
          >
            {submitting ? (
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            ) : (
              <LogIn className="h-4 w-4" aria-hidden="true" />
            )}
            <span>
              {submitting ? t("login.submitting", { ns: "auth" }) : t("login.submit", { ns: "auth" })}
            </span>
          </button>
        </form>

        <div className="relative flex items-center justify-center">
          <div className="w-full border-t border-light-outline-variant dark:border-dark-outline-variant" />
          <span className="bg-light-surface px-3 font-body text-body-sm text-light-on-surface-variant dark:bg-dark-surface dark:text-dark-on-surface-variant">
            {t("login.orDivider", { ns: "auth" })}
          </span>
        </div>

        <div className="flex flex-col gap-gutter-sm">
          <button
            type="button"
            onClick={() => handleOAuthStart("google")}
            className="inline-flex w-full items-center justify-center gap-gutter-sm rounded border border-light-outline-variant bg-light-surface px-4 py-2.5 font-label text-label-lg text-light-on-surface shadow-xs transition-colors hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
          >
            <svg className="h-4 w-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
              <path
                fill="#4285F4"
                d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
              />
              <path
                fill="#34A853"
                d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
              />
              <path
                fill="#FBBC05"
                d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"
              />
              <path
                fill="#EA4335"
                d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
              />
            </svg>
            <span>{t("login.continueGoogle", { ns: "auth" })}</span>
          </button>

          <button
            type="button"
            onClick={() => handleOAuthStart("facebook")}
            className="inline-flex w-full items-center justify-center gap-gutter-sm rounded border border-light-outline-variant bg-light-surface px-4 py-2.5 font-label text-label-lg text-light-on-surface shadow-xs transition-colors hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
          >
            <svg className="h-4 w-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
              <path
                fill="#1877F2"
                d="M24 12.073c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z"
              />
            </svg>
            <span>{t("login.continueFacebook", { ns: "auth" })}</span>
          </button>
        </div>

        <footer className="pt-1 text-center font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
          {t("login.noAccount", { ns: "auth" })}{" "}
          <Link
            to="/register"
            className="font-label text-label-lg text-light-primary hover:underline dark:text-dark-primary"
          >
            {t("login.registerLink", { ns: "auth" })}
          </Link>
        </footer>
      </article>
    </AuthLayout>
  );
}
