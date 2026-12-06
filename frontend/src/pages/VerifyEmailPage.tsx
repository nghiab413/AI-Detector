/**
 * Stitch S01 - Email Verification Page (pending resend countdown + verified success state).
 * Backend verification endpoints (/auth/verify-email/*) are scheduled for Phase 3.
 */

import { BadgeCheck, MailOpen, RefreshCw } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { AuthLayout } from "../components/AuthLayout";
import { useToast } from "../components/ToastProvider";

const RESEND_COOLDOWN_SECONDS = 45;

export function VerifyEmailPage(): ReactNode {
  const { t } = useTranslation("auth");
  const { pushToast } = useToast();
  const [searchParams] = useSearchParams();

  const email = searchParams.get("email");
  const isVerified = searchParams.get("status") === "verified" || Boolean(searchParams.get("token"));

  const [countdown, setCountdown] = useState(RESEND_COOLDOWN_SECONDS);

  useEffect(() => {
    if (isVerified || countdown <= 0) return;
    const timer = window.setInterval(() => {
      setCountdown((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => {
      window.clearInterval(timer);
    };
  }, [isVerified, countdown]);

  const handleResend = (): void => {
    if (countdown > 0) return;
    setCountdown(RESEND_COOLDOWN_SECONDS);
    pushToast({
      variant: "info",
      title: t("verify.phaseNotice"),
    });
  };

  const formattedCountdown = `00:${String(countdown).padStart(2, "0")}`;

  return (
    <AuthLayout
      headline={t("brandPanel.verify.headline")}
      description={t("brandPanel.verify.description")}
    >
      <article className="flex flex-col gap-gutter-lg rounded-md border border-light-outline-variant bg-light-surface p-gutter-lg shadow-sm sm:p-gutter-xl dark:border-dark-outline-variant dark:bg-dark-surface">
        {isVerified ? (
          <div className="flex flex-col items-center gap-gutter-md py-4 text-center">
            <div className="flex h-14 w-14 items-center justify-center rounded-full bg-success-container text-success">
              <BadgeCheck className="h-7 w-7" aria-hidden="true" />
            </div>
            <div className="flex flex-col gap-gutter-xs">
              <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
                {t("verify.verifiedTitle")}
              </h1>
              <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("verify.verifiedDesc")}
              </p>
              <p className="font-body text-body-sm text-info">{t("verify.phaseNotice")}</p>
            </div>
            <Link
              to="/login"
              className="inline-flex w-full items-center justify-center rounded bg-light-primary px-4 py-2.5 font-label text-label-lg text-light-on-primary shadow-sm hover:opacity-95 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              {t("verify.continueLogin")}
            </Link>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-gutter-md py-2 text-center">
            <div className="flex h-14 w-14 items-center justify-center rounded-full bg-light-primary-container text-light-primary dark:bg-dark-primary-container dark:text-dark-primary">
              <MailOpen className="h-7 w-7" aria-hidden="true" />
            </div>
            <div className="flex flex-col gap-gutter-xs">
              <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
                {t("verify.pendingTitle")}
              </h1>
              <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {email
                  ? t("verify.pendingDesc", { email })
                  : t("verify.pendingDescGeneric")}
              </p>
            </div>

            <div className="flex w-full items-center justify-between rounded border border-light-outline-variant bg-light-surface-container-low p-3 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
              <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("verify.resendWaitLabel")}
              </span>
              <span className="font-mono text-mono-sm text-light-on-surface tabular-nums dark:text-dark-on-surface">
                {formattedCountdown}
              </span>
            </div>

            <button
              type="button"
              disabled={countdown > 0}
              onClick={handleResend}
              className="inline-flex w-full items-center justify-center gap-gutter-sm rounded border border-light-outline-variant bg-light-surface px-4 py-2.5 font-label text-label-lg text-light-on-surface shadow-xs hover:bg-light-surface-container-low disabled:cursor-not-allowed disabled:opacity-60 dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
            >
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
              <span>
                {countdown > 0
                  ? t("verify.resendBtnCountdown", { seconds: countdown })
                  : t("verify.resendBtn")}
              </span>
            </button>

            <Link
              to="/register"
              className="font-label text-label-md text-light-primary hover:underline dark:text-dark-primary"
            >
              {t("verify.changeEmail")}
            </Link>
          </div>
        )}
      </article>
    </AuthLayout>
  );
}
