/**
 * Stitch S01 - OAuth Callback Page (loading & error states).
 * Backend OAuth PKCE endpoints (/auth/oauth/*) are scheduled for Phase 4.
 */

import { AlertCircle, Loader2 } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { AuthLayout } from "../components/AuthLayout";

export function OAuthCallbackPage(): ReactNode {
  const { t } = useTranslation("auth");
  const [searchParams] = useSearchParams();

  const providerRaw = searchParams.get("provider") ?? "Google";
  const provider = providerRaw.toLowerCase() === "facebook" ? "Facebook" : "Google";
  const hasError = Boolean(searchParams.get("error")) || !searchParams.get("code");

  return (
    <AuthLayout
      headline={t("brandPanel.oauth.headline")}
      description={t("brandPanel.oauth.description")}
    >
      <article className="flex flex-col gap-gutter-lg rounded-md border border-light-outline-variant bg-light-surface p-gutter-lg shadow-sm sm:p-gutter-xl dark:border-dark-outline-variant dark:bg-dark-surface">
        {hasError ? (
          <div className="flex flex-col items-center gap-gutter-md py-4 text-center">
            <div className="flex h-14 w-14 items-center justify-center rounded-full bg-error-container text-error">
              <AlertCircle className="h-7 w-7" aria-hidden="true" />
            </div>
            <div className="flex flex-col gap-gutter-xs">
              <h1 className="font-headline text-headline-md text-light-on-surface dark:text-dark-on-surface">
                {t("oauth.errorTitle")}
              </h1>
              <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("oauth.errorDesc")}
              </p>
            </div>
            <Link
              to="/login"
              className="inline-flex w-full items-center justify-center rounded bg-light-primary px-4 py-2.5 font-label text-label-lg text-light-on-primary shadow-sm hover:opacity-95 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              {t("oauth.backToLogin")}
            </Link>
          </div>
        ) : (
          <div role="status" className="flex flex-col items-center gap-gutter-md py-6 text-center">
            <div className="flex h-14 w-14 items-center justify-center rounded-full bg-light-primary-container text-light-primary dark:bg-dark-primary-container dark:text-dark-primary">
              <Loader2 className="h-7 w-7 animate-spin" aria-hidden="true" />
            </div>
            <div className="flex flex-col gap-gutter-xs">
              <h1 className="font-headline text-headline-md text-light-on-surface dark:text-dark-on-surface">
                {t("oauth.loadingTitle", { provider })}
              </h1>
              <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("oauth.loadingDesc")}
              </p>
            </div>
          </div>
        )}
      </article>
    </AuthLayout>
  );
}
