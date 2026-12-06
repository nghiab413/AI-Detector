/**
 * Stitch S01 - Forgot Password Page with privacy-preserving neutral notice.
 * Backend endpoint (/auth/forgot-password) is scheduled for Phase 3.
 */

import { AlertCircle, ArrowLeft, Mail, MailCheck } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, Navigate } from "react-router-dom";
import { AuthLayout } from "../components/AuthLayout";
import { useAuth } from "../lib/useAuth";

export function ForgotPasswordPage(): ReactNode {
  const { t } = useTranslation("auth");
  const { isAuthenticated } = useAuth();
  const [email, setEmail] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);

  if (isAuthenticated) {
    return <Navigate to="/dashboard" replace />;
  }

  const handleSubmit = (e: FormEvent): void => {
    e.preventDefault();
    const trimmed = email.trim();
    if (!trimmed || !trimmed.includes("@")) {
      setErrorMessage(t("login.invalidEmail"));
      return;
    }
    setErrorMessage(null);
    setSubmitted(true);
  };

  return (
    <AuthLayout
      headline={t("brandPanel.forgot.headline")}
      description={t("brandPanel.forgot.description")}
    >
      <article className="flex flex-col gap-gutter-lg rounded-md border border-light-outline-variant bg-light-surface p-gutter-lg shadow-sm sm:p-gutter-xl dark:border-dark-outline-variant dark:bg-dark-surface">
        <header className="flex flex-col gap-gutter-xs">
          <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
            {t("forgot.title")}
          </h1>
          <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("forgot.subtitle")}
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

        {submitted && (
          <div
            role="status"
            className="flex flex-col gap-1.5 rounded border border-info/20 bg-info-container px-4 py-3 text-on-info-container"
          >
            <div className="flex items-start gap-gutter-sm">
              <MailCheck className="mt-0.5 h-5 w-5 shrink-0 text-info" aria-hidden="true" />
              <span className="font-body text-body-md font-medium">
                {t("forgot.neutralSuccess")}
              </span>
            </div>
            <p className="pl-7 font-body text-body-sm opacity-90">{t("forgot.phaseNotice")}</p>
          </div>
        )}

        <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-gutter-md">
          <div className="flex flex-col gap-gutter-xs">
            <label
              htmlFor="forgot-email"
              className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
            >
              {t("forgot.emailLabel")}
            </label>
            <div className="relative flex items-center">
              <Mail
                className="pointer-events-none absolute left-3 h-4 w-4 text-light-on-surface-variant dark:text-dark-on-surface-variant"
                aria-hidden="true"
              />
              <input
                id="forgot-email"
                name="email"
                type="email"
                inputMode="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder={t("forgot.emailPlaceholder")}
                className="w-full rounded border border-light-outline-variant bg-light-surface py-2.5 pr-3 pl-10 font-body text-body-md text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:ring-2 focus:ring-light-primary-container focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:placeholder:text-dark-on-surface-variant"
              />
            </div>
          </div>

          <button
            type="submit"
            className="inline-flex w-full items-center justify-center gap-gutter-sm rounded bg-light-primary px-4 py-2.5 font-label text-label-lg text-light-on-primary shadow-sm transition-opacity hover:opacity-95 dark:bg-dark-primary dark:text-dark-on-primary"
          >
            <span>{t("forgot.submit")}</span>
          </button>
        </form>

        <footer className="pt-1 text-center">
          <Link
            to="/login"
            className="inline-flex items-center gap-1.5 font-label text-label-lg text-light-primary hover:underline dark:text-dark-primary"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
            <span>{t("forgot.backToLogin")}</span>
          </Link>
        </footer>
      </article>
    </AuthLayout>
  );
}
