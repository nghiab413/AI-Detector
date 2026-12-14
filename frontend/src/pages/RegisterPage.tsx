/**
 * Stitch S01 - Register Page with password strength meter, policy checklist,
 * password visibility toggles, and uniform anti-enumeration notice.
 */

import {
  AlertCircle,
  CheckCircle2,
  Circle,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  Mail,
  ShieldCheck,
  UserPlus,
  X,
} from "lucide-react";
import { type FormEvent, type KeyboardEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, Navigate } from "react-router-dom";
import { AuthLayout } from "../components/AuthLayout";
import { getActiveLocale } from "../i18n";
import {
  ApiError,
  buildOAuthStartUrl,
  redirectToExternalUrl,
  registerUser,
} from "../lib/apiClient";
import { useAuth } from "../lib/useAuth";

const COMMON_PASSWORDS = new Set([
  "password1234",
  "123456789012",
  "qwertyuiop12",
  "administrator",
  "iloveyou1234",
]);

export interface PasswordRuleResult {
  minLen: boolean;
  notCommon: boolean;
  hasVariety: boolean;
  matches: boolean;
  score: number;
}

export function evaluatePasswordRules(password: string, confirm: string): PasswordRuleResult {
  const lower = password.toLowerCase();
  const minLen = password.length >= 12 && password.length <= 128;
  const notCommon =
    password.length > 0 && !COMMON_PASSWORDS.has(lower) && new Set(lower).size > 2;
  const hasVariety = /[A-Za-z]/.test(password) && /\d/.test(password);
  const matches = password.length > 0 && password === confirm;

  let score = 0;
  if (minLen) score += 2;
  else if (password.length >= 6) score += 1;
  if (/[A-Z]/.test(password) && /[a-z]/.test(password)) score += 1;
  if (/[^A-Za-z0-9]/.test(password) || hasVariety) score += 1;

  return { minLen, notCommon, hasVariety, matches, score: Math.min(4, score) };
}

export function RegisterPage(): ReactNode {
  const { t, i18n } = useTranslation(["auth", "common"]);
  const { isAuthenticated } = useAuth();

  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [capsLockOn, setCapsLockOn] = useState(false);
  const [acceptedTerms, setAcceptedTerms] = useState(true);
  const [policyModal, setPolicyModal] = useState<"terms" | "privacy" | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [acceptedMessage, setAcceptedMessage] = useState<string | null>(null);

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

  const strengthColorClass =
    strengthLevel === "strong"
      ? "bg-success"
      : strengthLevel === "medium"
        ? "bg-warning"
        : "bg-error";

  const strengthTextClass =
    strengthLevel === "strong"
      ? "text-success"
      : strengthLevel === "medium"
        ? "text-warning"
        : "text-error";

  const strengthLabel =
    strengthLevel === "strong"
      ? t("register.strengthStrong", { ns: "auth" })
      : strengthLevel === "medium"
        ? t("register.strengthMedium", { ns: "auth" })
        : t("register.strengthWeak", { ns: "auth" });

  const handleSubmit = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setErrorMessage(t("register.invalidEmail", { ns: "auth" }));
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
    if (!acceptedTerms) {
      setErrorMessage(t("register.termsRequired", { ns: "auth" }));
      return;
    }

    setErrorMessage(null);
    setSubmitting(true);
    try {
      const resp = await registerUser(trimmedEmail, password, {
        display_name: displayName.trim() || undefined,
        locale: getActiveLocale(),
      });
      setAcceptedMessage(resp.message);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        const detailMsg = err.details[0]?.message;
        setErrorMessage(detailMsg || err.message);
      } else {
        setErrorMessage(t("login.networkError", { ns: "auth" }));
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleOAuthStart = (provider: "google" | "facebook"): void => {
    const startUrl = buildOAuthStartUrl(provider, {
      next: "/dashboard",
      locale: i18n.language,
    });
    redirectToExternalUrl(startUrl);
  };

  const ruleItems = [
    { ok: rules.minLen, label: t("register.ruleLength", { ns: "auth" }) },
    { ok: rules.notCommon, label: t("register.ruleNotCommon", { ns: "auth" }) },
    { ok: rules.hasVariety, label: t("register.ruleVariety", { ns: "auth" }) },
    { ok: rules.matches, label: t("register.ruleMatch", { ns: "auth" }) },
  ];

  return (
    <AuthLayout
      headline={t("brandPanel.register.headline", { ns: "auth" })}
      description={t("brandPanel.register.description", { ns: "auth" })}
      footerText={t("brand.securityFooter", { ns: "common" })}
    >
      <article className="flex flex-col gap-gutter-lg rounded-md border border-light-outline-variant bg-light-surface p-gutter-lg shadow-sm sm:p-gutter-xl dark:border-dark-outline-variant dark:bg-dark-surface">
        <header className="flex flex-col gap-gutter-xs">
          <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
            {t("register.title", { ns: "auth" })}
          </h1>
          <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("register.subtitle", { ns: "auth" })}
          </p>
        </header>

        {acceptedMessage ? (
          <div
            role="status"
            className="flex flex-col gap-4 rounded border border-success/20 bg-success-container p-4 text-on-success-container"
          >
            <p className="font-body text-body-md font-medium">{acceptedMessage}</p>
            <div className="flex flex-col gap-2">
              <Link
                to="/login"
                className="inline-flex w-full items-center justify-center rounded bg-light-primary px-4 py-2.5 font-label text-label-lg text-light-on-primary shadow-xs hover:opacity-95 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {t("register.acceptedToLogin", { ns: "auth" })}
              </Link>
              <Link
                to={`/verify-email?email=${encodeURIComponent(email.trim())}`}
                className="text-center font-label text-label-md text-light-primary hover:underline dark:text-dark-primary"
              >
                {t("verify.pendingTitle", { ns: "auth" })}
              </Link>
            </div>
          </div>
        ) : (
          <>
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
                  htmlFor="register-display-name"
                  className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
                >
                  {t("register.displayNameLabel", { ns: "auth" })}
                </label>
                <input
                  id="register-display-name"
                  name="display_name"
                  type="text"
                  autoComplete="name"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder={t("register.displayNamePlaceholder", { ns: "auth" })}
                  className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2.5 font-body text-body-md text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:ring-2 focus:ring-light-primary-container focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:placeholder:text-dark-on-surface-variant"
                />
                {displayName.trim().length > 0 && (
                  <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                    {t("register.displayNameHint", { ns: "auth" })}
                  </span>
                )}
              </div>

              <div className="flex flex-col gap-gutter-xs">
                <label
                  htmlFor="register-email"
                  className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
                >
                  {t("register.emailLabel", { ns: "auth" })}
                </label>
                <div className="relative flex items-center">
                  <Mail
                    className="pointer-events-none absolute left-3 h-4 w-4 text-light-on-surface-variant dark:text-dark-on-surface-variant"
                    aria-hidden="true"
                  />
                  <input
                    id="register-email"
                    name="email"
                    type="email"
                    inputMode="email"
                    autoComplete="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder={t("register.emailPlaceholder", { ns: "auth" })}
                    className="w-full rounded border border-light-outline-variant bg-light-surface py-2.5 pr-3 pl-10 font-body text-body-md text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:ring-2 focus:ring-light-primary-container focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:placeholder:text-dark-on-surface-variant"
                  />
                </div>
              </div>

              <div className="flex flex-col gap-gutter-xs">
                <label
                  htmlFor="register-password"
                  className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
                >
                  {t("register.passwordLabel", { ns: "auth" })}
                </label>
                <div className="relative flex items-center">
                  <Lock
                    className="pointer-events-none absolute left-3 h-4 w-4 text-light-on-surface-variant dark:text-dark-on-surface-variant"
                    aria-hidden="true"
                  />
                  <input
                    id="register-password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    autoComplete="new-password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    onKeyUp={(e: KeyboardEvent<HTMLInputElement>) =>
                      setCapsLockOn(e.getModifierState("CapsLock"))
                    }
                    onBlur={() => setCapsLockOn(false)}
                    placeholder={t("register.passwordPlaceholder", { ns: "auth" })}
                    className="w-full rounded border border-light-outline-variant bg-light-surface py-2.5 pr-10 pl-10 font-body text-body-md text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:ring-2 focus:ring-light-primary-container focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:placeholder:text-dark-on-surface-variant"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    aria-label={t("register.togglePasswordAria", { ns: "auth" })}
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

                {/* Live Strength Meter */}
                <div className="flex flex-col gap-1.5 pt-1">
                  <div className="flex items-center justify-between">
                    <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                      {t("register.strengthTitle", { ns: "auth" })}
                    </span>
                    {password.length > 0 && (
                      <span className={`font-label text-label-md ${strengthTextClass}`}>
                        {strengthLabel}
                      </span>
                    )}
                  </div>
                  <div className="grid grid-cols-4 gap-1.5" aria-hidden="true">
                    {[0, 1, 2, 3].map((idx) => (
                      <div
                        key={idx}
                        className={`h-1.5 rounded-full transition-colors ${
                          idx < filledBars
                            ? strengthColorClass
                            : "bg-light-surface-container-high dark:bg-dark-surface-container-high"
                        }`}
                      />
                    ))}
                  </div>

                  <ul className="space-y-1 pt-1">
                    {ruleItems.map((item) => (
                      <li
                        key={item.label}
                        className={`flex items-center gap-2 font-body text-body-sm ${
                          item.ok
                            ? "text-success"
                            : "text-light-on-surface-variant dark:text-dark-on-surface-variant"
                        }`}
                      >
                        {item.ok ? (
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        ) : (
                          <Circle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        )}
                        <span>{item.label}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>

              <div className="flex flex-col gap-gutter-xs">
                <label
                  htmlFor="register-confirm"
                  className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
                >
                  {t("register.confirmPasswordLabel", { ns: "auth" })}
                </label>
                <div className="relative flex items-center">
                  <ShieldCheck
                    className="pointer-events-none absolute left-3 h-4 w-4 text-light-on-surface-variant dark:text-dark-on-surface-variant"
                    aria-hidden="true"
                  />
                  <input
                    id="register-confirm"
                    name="confirmPassword"
                    type={showConfirm ? "text" : "password"}
                    autoComplete="new-password"
                    required
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder={t("register.confirmPasswordPlaceholder", { ns: "auth" })}
                    className="w-full rounded border border-light-outline-variant bg-light-surface py-2.5 pr-10 pl-10 font-body text-body-md text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:ring-2 focus:ring-light-primary-container focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:placeholder:text-dark-on-surface-variant"
                  />
                  <button
                    type="button"
                    onClick={() => setShowConfirm((prev) => !prev)}
                    aria-label={t("register.toggleConfirmAria", { ns: "auth" })}
                    className="absolute right-2 inline-flex h-8 w-8 items-center justify-center rounded text-light-on-surface-variant hover:bg-light-surface-container dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container"
                  >
                    {showConfirm ? (
                      <EyeOff className="h-4 w-4" aria-hidden="true" />
                    ) : (
                      <Eye className="h-4 w-4" aria-hidden="true" />
                    )}
                  </button>
                </div>
              </div>

              <label className="flex cursor-pointer items-start gap-gutter-sm select-none">
                <input
                  type="checkbox"
                  checked={acceptedTerms}
                  onChange={(e) => setAcceptedTerms(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded-sm border-light-outline-variant text-light-primary focus:ring-light-primary dark:border-dark-outline-variant"
                />
                <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                  {t("register.termsPrefix", { ns: "auth" })}{" "}
                  <button
                    type="button"
                    onClick={() => setPolicyModal("terms")}
                    className="font-medium text-light-primary hover:underline dark:text-dark-primary"
                  >
                    {t("register.termsLink", { ns: "auth" })}
                  </button>{" "}
                  {t("register.termsAnd", { ns: "auth" })}{" "}
                  <button
                    type="button"
                    onClick={() => setPolicyModal("privacy")}
                    className="font-medium text-light-primary hover:underline dark:text-dark-primary"
                  >
                    {t("register.privacyLink", { ns: "auth" })}
                  </button>{" "}
                  {t("register.termsSuffix", { ns: "auth" })}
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
                  <UserPlus className="h-4 w-4" aria-hidden="true" />
                )}
                <span>
                  {submitting
                    ? t("register.submitting", { ns: "auth" })
                    : t("register.submit", { ns: "auth" })}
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
          </>
        )}

        <footer className="pt-1 text-center font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
          {t("register.hasAccount", { ns: "auth" })}{" "}
          <Link
            to="/login"
            className="font-label text-label-lg text-light-primary hover:underline dark:text-dark-primary"
          >
            {t("register.loginLink", { ns: "auth" })}
          </Link>
        </footer>
      </article>

      {policyModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="policy-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
        >
          <div className="w-full max-w-lg rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xl dark:border-dark-outline-variant dark:bg-dark-surface">
            <div className="flex items-start justify-between gap-4">
              <h2
                id="policy-modal-title"
                className="font-headline text-headline-sm text-light-on-surface dark:text-dark-on-surface"
              >
                {policyModal === "terms"
                  ? t("register.termsModalTitle", { ns: "auth" })
                  : t("register.privacyModalTitle", { ns: "auth" })}
              </h2>
              <button
                type="button"
                onClick={() => setPolicyModal(null)}
                aria-label={t("actions.close", { ns: "common" })}
                className="inline-flex h-8 w-8 items-center justify-center rounded text-light-on-surface-variant hover:bg-light-surface-container dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
            <div className="mt-4 space-y-3 font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              <p>
                {policyModal === "terms"
                  ? t("register.termsModalBody1", { ns: "auth" })
                  : t("register.privacyModalBody1", { ns: "auth" })}
              </p>
              <p>
                {policyModal === "terms"
                  ? t("register.termsModalBody2", { ns: "auth" })
                  : t("register.privacyModalBody2", { ns: "auth" })}
              </p>
              <p>
                {policyModal === "terms"
                  ? t("register.termsModalBody3", { ns: "auth" })
                  : t("register.privacyModalBody3", { ns: "auth" })}
              </p>
            </div>
            <div className="mt-6 flex justify-end">
              <button
                type="button"
                onClick={() => setPolicyModal(null)}
                className="rounded bg-light-primary px-4 py-2 font-label text-label-lg text-light-on-primary hover:opacity-95 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {t("register.closePolicyModal", { ns: "auth" })}
              </button>
            </div>
          </div>
        </div>
      )}
    </AuthLayout>
  );
}
