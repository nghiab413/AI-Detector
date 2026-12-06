/**
 * Stitch S01.6 - OAuth Callback Page (Google OIDC & Facebook Graph PKCE).
 * Completes cookie-backed refresh into in-memory JWT or displays mapped error states.
 */

import { AlertCircle, CheckCircle2, Loader2 } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AuthLayout } from "../components/AuthLayout";
import { useToast } from "../components/ToastProvider";
import { bootstrapAuthSession, silentRefresh } from "../lib/apiClient";

const KNOWN_OAUTH_ERRORS = new Set([
  "access_denied",
  "link_required",
  "email_unavailable",
  "invalid_state",
  "already_linked",
  "registration_disabled",
  "provider_disabled",
  "account_disabled",
  "rate_limited",
  "provider_error",
]);

function sanitizeRelativeNext(raw: string | null, fallback: string): string {
  if (!raw) return fallback;
  const trimmed = raw.trim();
  if (
    !trimmed.startsWith("/") ||
    trimmed.startsWith("//") ||
    trimmed.includes("\\")
  ) {
    return fallback;
  }
  return trimmed;
}

export function OAuthCallbackPage(): ReactNode {
  const { t } = useTranslation(["auth", "profile"]);
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const rawProvider = params.get("provider");
  const providerLabel =
    rawProvider === "facebook"
      ? t("oauth.providerFacebook", { ns: "auth" })
      : t("oauth.providerGoogle", { ns: "auth" });

  const urlError = params.get("error");
  const statusParam = params.get("status");
  const safeNext = sanitizeRelativeNext(
    params.get("next"),
    statusParam === "linked" ? "/settings?tab=linked" : "/dashboard",
  );

  const initialError =
    urlError || (statusParam !== "ok" && statusParam !== "linked" ? "invalid_state" : null);
  const [resolvedError, setResolvedError] = useState<string | null>(initialError);
  const [linkedDone, setLinkedDone] = useState(false);

  useEffect(() => {
    if (initialError) {
      setResolvedError(initialError);
      return;
    }

    let cancelled = false;
    const finish = async (): Promise<void> => {
      if (statusParam === "linked") {
        await bootstrapAuthSession();
        if (cancelled) return;
        setLinkedDone(true);
        pushToast({
          variant: "success",
          title: t("linked.linkedSuccessToast", {
            ns: "profile",
            provider: providerLabel,
          }),
        });
        navigate(safeNext, { replace: true });
        return;
      }

      const ok = await silentRefresh();
      if (cancelled) return;
      if (ok) {
        navigate(safeNext, { replace: true });
      } else {
        setResolvedError("invalid_state");
      }
    };

    void finish();
    return () => {
      cancelled = true;
    };
  }, [initialError, navigate, providerLabel, pushToast, safeNext, statusParam, t]);

  const knownErrKey =
    resolvedError && KNOWN_OAUTH_ERRORS.has(resolvedError) ? resolvedError : null;
  const isSettingsReturn = safeNext.startsWith("/settings");

  return (
    <AuthLayout
      headline={t("brandPanel.oauth.headline", { ns: "auth" })}
      description={t("brandPanel.oauth.description", { ns: "auth" })}
    >
      <div className="flex flex-col items-center gap-gutter-md py-6 text-center">
        {resolvedError ? (
          <>
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-error-container text-error">
              <AlertCircle className="h-6 w-6" aria-hidden="true" />
            </div>
            <h1 className="font-headline text-headline-md text-light-on-surface dark:text-dark-on-surface">
              {t("oauth.errorTitle", { ns: "auth" })}
            </h1>
            {knownErrKey ? (
              <div className="flex flex-col gap-1">
                <p className="font-title text-title-sm text-light-on-surface dark:text-dark-on-surface">
                  {t(`oauth.errors.${knownErrKey}.title` as never, {
                    ns: "auth",
                    provider: providerLabel,
                  })}
                </p>
                <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                  {t(`oauth.errors.${knownErrKey}.desc` as never, {
                    ns: "auth",
                    provider: providerLabel,
                  })}
                </p>
              </div>
            ) : (
              <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("oauth.errorDesc", { ns: "auth" })}
              </p>
            )}
            <Link
              to={isSettingsReturn ? "/settings?tab=linked" : "/login"}
              className="mt-2 inline-flex items-center justify-center rounded bg-light-primary px-4 py-2.5 font-label text-label-lg text-light-on-primary shadow-sm dark:bg-dark-primary dark:text-dark-on-primary"
            >
              {isSettingsReturn
                ? t("oauth.backToSettings", { ns: "auth" })
                : t("oauth.backToLogin", { ns: "auth" })}
            </Link>
          </>
        ) : linkedDone ? (
          <>
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-success-container text-success">
              <CheckCircle2 className="h-6 w-6" aria-hidden="true" />
            </div>
            <h1 className="font-headline text-headline-md text-light-on-surface dark:text-dark-on-surface">
              {t("oauth.successLinkingTitle", { ns: "auth", provider: providerLabel })}
            </h1>
          </>
        ) : (
          <>
            <Loader2
              className="h-10 w-10 animate-spin text-light-primary dark:text-dark-primary"
              aria-hidden="true"
            />
            <h1 className="font-headline text-headline-md text-light-on-surface dark:text-dark-on-surface">
              {t("oauth.loadingTitle", { ns: "auth", provider: providerLabel })}
            </h1>
            <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("oauth.loadingDesc", { ns: "auth" })}
            </p>
          </>
        )}
      </div>
    </AuthLayout>
  );
}
