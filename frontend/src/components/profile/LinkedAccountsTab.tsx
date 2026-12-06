/**
 * Stitch S02 - Linked Accounts & Danger Zone Tab (Google/Facebook OAuth link/unlink + Delete Account).
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Link2, Trash2, Unlink, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import {
  ApiError,
  deleteAccount,
  getLinkedOAuthAccounts,
  getMyProfile,
  redirectToExternalUrl,
  startOAuthLink,
  unlinkOAuthAccount,
} from "../../lib/apiClient";
import { useAuth } from "../../lib/useAuth";
import type { OAuthProviderName, UserPublic } from "../../schemas/api";
import { useToast } from "../ToastProvider";

interface LinkedAccountsTabProps {
  user: UserPublic | null;
}

export function LinkedAccountsTab({ user }: LinkedAccountsTabProps): ReactNode {
  const { t } = useTranslation(["profile", "common"]);
  const { pushToast } = useToast();
  const { isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [busyProvider, setBusyProvider] = useState<OAuthProviderName | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [confirmPassword, setConfirmPassword] = useState("");
  const [confirmEmail, setConfirmEmail] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const accountsQuery = useQuery({
    queryKey: ["me", "oauth"],
    queryFn: getLinkedOAuthAccounts,
    enabled: isAuthenticated,
  });

  const items = accountsQuery.data?.items ?? [];
  const hasPassword = accountsQuery.data?.has_password ?? user?.has_password ?? true;
  const canUnlink =
    accountsQuery.data?.can_unlink ?? ((hasPassword ? 1 : 0) + items.length > 1);

  const providerLabel = (provider: OAuthProviderName): string =>
    provider === "google"
      ? t("linked.google", { ns: "profile" })
      : t("linked.facebook", { ns: "profile" });

  const handleConnect = async (provider: OAuthProviderName): Promise<void> => {
    setErrorMessage(null);
    setBusyProvider(provider);
    try {
      const res = await startOAuthLink(provider, "/settings?tab=linked");
      redirectToExternalUrl(res.authorize_url);
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof ApiError
          ? err.message
          : t("linked.linkStartError", { ns: "profile" }),
      );
      setBusyProvider(null);
    }
  };

  const handleUnlink = async (provider: OAuthProviderName): Promise<void> => {
    setErrorMessage(null);
    setBusyProvider(provider);
    try {
      await unlinkOAuthAccount(provider);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["me", "oauth"] }),
        getMyProfile(),
      ]);
      pushToast({
        variant: "success",
        title: t("linked.unlinkedSuccessToast", {
          ns: "profile",
          provider: providerLabel(provider),
        }),
      });
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof ApiError
          ? err.message
          : t("linked.unlinkError", { ns: "profile" }),
      );
    } finally {
      setBusyProvider(null);
    }
  };

  const handleDeleteAccount = async (): Promise<void> => {
    if (hasPassword && !confirmPassword) {
      setErrorMessage(t("linked.missingPassword", { ns: "profile" }));
      return;
    }
    if (
      !hasPassword &&
      (!confirmEmail.trim() ||
        confirmEmail.trim().toLowerCase() !== (user?.email ?? "").toLowerCase())
    ) {
      setErrorMessage(t("linked.missingConfirmEmail", { ns: "profile" }));
      return;
    }

    setErrorMessage(null);
    setDeleting(true);
    try {
      await deleteAccount(
        hasPassword
          ? { password: confirmPassword }
          : { confirm_email: confirmEmail.trim() },
      );
      queryClient.clear();
      navigate("/login", { replace: true });
    } catch (err: unknown) {
      setErrorMessage(
        err instanceof ApiError ? err.message : t("linked.deleteError", { ns: "profile" }),
      );
    } finally {
      setDeleting(false);
    }
  };

  const providers: readonly {
    key: OAuthProviderName;
    name: string;
    badge: string;
    badgeColor: string;
  }[] = [
    {
      key: "google",
      name: t("linked.google", { ns: "profile" }),
      badge: "G",
      badgeColor: "#4285F4",
    },
    {
      key: "facebook",
      name: t("linked.facebook", { ns: "profile" }),
      badge: "f",
      badgeColor: "#1877F2",
    },
  ];

  return (
    <div className="flex flex-col gap-gutter-lg">
      {errorMessage && !deleteOpen && (
        <div
          role="alert"
          className="rounded border border-error/20 bg-error-container px-4 py-3 font-body text-body-md text-on-error-container"
        >
          {errorMessage}
        </div>
      )}

      {/* Linked Providers Card */}
      <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
        <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
          {t("linked.title", { ns: "profile" })}
        </h2>

        {!canUnlink && items.length > 0 && (
          <p className="rounded border border-info/20 bg-info-container px-3.5 py-2.5 font-body text-body-sm text-on-info-container">
            {t("linked.cannotUnlinkLast", { ns: "profile" })}
          </p>
        )}

        <div className="flex flex-col divide-y divide-light-outline-variant dark:divide-dark-outline-variant">
          {providers.map((prov) => {
            const linked = items.find((item) => item.provider === prov.key);
            const isBusy = busyProvider === prov.key;
            return (
              <div
                key={prov.key}
                className="flex flex-wrap items-center justify-between gap-4 py-4 first:pt-2 last:pb-2"
              >
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-full border border-light-outline-variant bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
                    <span
                      className="font-label text-title-sm"
                      style={{ color: prov.badgeColor }}
                    >
                      {prov.badge}
                    </span>
                  </div>
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-label text-label-lg text-light-on-surface dark:text-dark-on-surface">
                        {prov.name}
                      </p>
                      {linked && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-success-container px-2.5 py-0.5 font-label text-label-sm text-on-success-container">
                          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                          {t("linked.connected", { ns: "profile" })}
                        </span>
                      )}
                    </div>
                    <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                      {linked
                        ? linked.email_at_link
                          ? t("linked.connectedEmail", {
                              ns: "profile",
                              email: linked.email_at_link,
                            })
                          : t("linked.connected", { ns: "profile" })
                        : t("linked.notLinked", { ns: "profile" })}
                    </p>
                  </div>
                </div>

                {linked ? (
                  <button
                    type="button"
                    disabled={!canUnlink || isBusy}
                    title={
                      !canUnlink ? t("linked.cannotUnlinkLast", { ns: "profile" }) : undefined
                    }
                    onClick={() => void handleUnlink(prov.key)}
                    className="inline-flex items-center gap-1.5 rounded border border-error/40 px-3.5 py-2 font-label text-label-md text-error transition-colors hover:bg-error-container/60 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Unlink className="h-4 w-4" aria-hidden="true" />
                    <span>{t("linked.unlink", { ns: "profile" })}</span>
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => void handleConnect(prov.key)}
                    className="inline-flex items-center gap-1.5 rounded border border-light-outline px-3.5 py-2 font-label text-label-md text-light-on-surface transition-colors hover:bg-light-surface-container-low disabled:opacity-60 dark:border-dark-outline dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
                  >
                    <Link2 className="h-4 w-4" aria-hidden="true" />
                    <span>{t("linked.connect", { ns: "profile" })}</span>
                  </button>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* Danger Zone */}
      <section className="flex flex-col gap-gutter-md rounded-md border border-error/30 bg-error-container/40 p-6">
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-2 text-error">
            <AlertTriangle className="h-5 w-5" aria-hidden="true" />
            <h2 className="font-title text-title-md">
              {t("linked.dangerTitle", { ns: "profile" })}
            </h2>
          </div>
          <p className="font-body text-body-md text-on-error-container">
            {t("linked.dangerDesc", { ns: "profile" })}
          </p>
        </div>

        <div>
          <button
            type="button"
            onClick={() => {
              setErrorMessage(null);
              setConfirmPassword("");
              setConfirmEmail("");
              setDeleteOpen(true);
            }}
            className="inline-flex items-center gap-gutter-xs rounded bg-error px-4 py-2.5 font-label text-label-lg text-white shadow-sm"
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
            <span>{t("linked.deleteButton", { ns: "profile" })}</span>
          </button>
        </div>
      </section>

      {/* Delete Account Modal */}
      {deleteOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-account-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-xs"
        >
          <div className="flex w-full max-w-md flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xl dark:border-dark-outline-variant dark:bg-dark-surface">
            <div className="flex items-center justify-between gap-4">
              <h3
                id="delete-account-title"
                className="font-title text-title-lg text-error"
              >
                {t("linked.deleteModalTitle", { ns: "profile" })}
              </h3>
              <button
                type="button"
                aria-label={t("actions.close", { ns: "common" })}
                onClick={() => setDeleteOpen(false)}
                className="rounded p-1.5 text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>

            <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {hasPassword
                ? t("linked.deleteModalDesc", {
                    ns: "profile",
                    email: user?.email ?? "—",
                  })
                : t("linked.deleteModalEmailDesc", {
                    ns: "profile",
                    email: user?.email ?? "—",
                  })}
            </p>

            {errorMessage && (
              <div
                role="alert"
                className="rounded border border-error/20 bg-error-container px-3 py-2 font-body text-body-sm text-on-error-container"
              >
                {errorMessage}
              </div>
            )}

            {hasPassword ? (
              <label className="flex flex-col gap-gutter-xs">
                <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                  {t("linked.confirmPasswordLabel", { ns: "profile" })}
                </span>
                <input
                  type="password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder={t("linked.confirmPasswordPlaceholder", {
                    ns: "profile",
                  })}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
                />
              </label>
            ) : (
              <label className="flex flex-col gap-gutter-xs">
                <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                  {t("linked.confirmEmailLabel", { ns: "profile" })}
                </span>
                <input
                  type="email"
                  value={confirmEmail}
                  onChange={(e) => setConfirmEmail(e.target.value)}
                  placeholder={user?.email ?? t("linked.confirmEmailPlaceholder", { ns: "profile" })}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
                />
              </label>
            )}

            <div className="flex items-center justify-end gap-gutter-sm pt-2">
              <button
                type="button"
                onClick={() => setDeleteOpen(false)}
                className="rounded border border-light-outline-variant px-4 py-2 font-label text-label-lg text-light-on-surface dark:border-dark-outline-variant dark:text-dark-on-surface"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="button"
                disabled={deleting}
                onClick={() => void handleDeleteAccount()}
                className="rounded bg-error px-4 py-2 font-label text-label-lg text-white shadow-sm disabled:opacity-60"
              >
                {deleting
                  ? t("linked.deletingBtn", { ns: "profile" })
                  : t("linked.confirmDeleteBtn", { ns: "profile" })}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
