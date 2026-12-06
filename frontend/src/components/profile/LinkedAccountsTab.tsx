/**
 * Stitch S02 - Linked Accounts & Danger Zone Tab:
 * - OAuth provider link rows (Phase 4)
 * - Permanent Account Deletion card + accessible confirmation modal wired to DELETE /api/v1/account
 */

import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Trash2, X } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { ApiError, deleteAccount } from "../../lib/apiClient";
import type { UserPublic } from "../../schemas/api";
import { useToast } from "../ToastProvider";

interface LinkedAccountsTabProps {
  user: UserPublic | null;
}

export function LinkedAccountsTab({ user }: LinkedAccountsTabProps): ReactNode {
  const { t } = useTranslation(["profile", "common"]);
  const { pushToast } = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!deleteModalOpen) return;
    const onKeyDown = (e: KeyboardEvent): void => {
      if (e.key === "Escape") setDeleteModalOpen(false);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [deleteModalOpen]);

  const handleOAuthConnect = (): void => {
    pushToast({
      variant: "info",
      title: t("linked.notLinked", { ns: "profile" }),
    });
  };

  const handleDeleteAccount = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    if (!password) {
      setErrorMessage(t("linked.missingPassword", { ns: "profile" }));
      return;
    }
    setErrorMessage(null);
    setDeleting(true);
    try {
      await deleteAccount(password);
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

  return (
    <div className="flex flex-col gap-gutter-lg">
      {/* Linked Accounts Card */}
      <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
        <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
          {t("linked.title", { ns: "profile" })}
        </h2>

        {/* Google Row */}
        <div className="flex flex-wrap items-center justify-between gap-4 rounded border border-light-outline-variant p-4 dark:border-dark-outline-variant">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded border border-light-outline-variant bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
              <svg className="h-5 w-5" viewBox="0 0 24 24" aria-hidden="true">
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
            </div>
            <div className="flex flex-col">
              <span className="font-label text-label-lg text-light-on-surface dark:text-dark-on-surface">
                {t("linked.google", { ns: "profile" })}
              </span>
              <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("linked.notLinked", { ns: "profile" })}
              </span>
            </div>
          </div>
          <button
            type="button"
            onClick={handleOAuthConnect}
            className="rounded border border-light-outline-variant bg-light-surface px-3.5 py-2 font-label text-label-md text-light-on-surface hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
          >
            {t("linked.connect", { ns: "profile" })}
          </button>
        </div>

        {/* Facebook Row */}
        <div className="flex flex-wrap items-center justify-between gap-4 rounded border border-light-outline-variant p-4 dark:border-dark-outline-variant">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded border border-light-outline-variant bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
              <svg className="h-5 w-5" viewBox="0 0 24 24" aria-hidden="true">
                <path
                  fill="#1877F2"
                  d="M24 12.073c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z"
                />
              </svg>
            </div>
            <div className="flex flex-col">
              <span className="font-label text-label-lg text-light-on-surface dark:text-dark-on-surface">
                {t("linked.facebook", { ns: "profile" })}
              </span>
              <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("linked.notLinked", { ns: "profile" })}
              </span>
            </div>
          </div>
          <button
            type="button"
            onClick={handleOAuthConnect}
            className="rounded border border-light-outline-variant bg-light-surface px-3.5 py-2 font-label text-label-md text-light-on-surface hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
          >
            {t("linked.connect", { ns: "profile" })}
          </button>
        </div>
      </section>

      {/* Danger Zone */}
      <section className="flex flex-wrap items-center justify-between gap-4 rounded-md border border-error/30 bg-light-surface p-6 shadow-xs dark:bg-dark-surface">
        <div className="flex max-w-xl flex-col gap-1">
          <div className="flex items-center gap-2 text-error">
            <AlertTriangle className="h-5 w-5" aria-hidden="true" />
            <h2 className="font-title text-title-md">
              {t("linked.dangerTitle", { ns: "profile" })}
            </h2>
          </div>
          <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("linked.dangerDesc", { ns: "profile" })}
          </p>
        </div>

        <button
          type="button"
          onClick={() => {
            setErrorMessage(null);
            setPassword("");
            setDeleteModalOpen(true);
          }}
          className="inline-flex items-center gap-2 rounded bg-error px-4 py-2 font-label text-label-lg text-on-error shadow-sm hover:opacity-95"
        >
          <Trash2 className="h-4 w-4" aria-hidden="true" />
          <span>{t("linked.deleteButton", { ns: "profile" })}</span>
        </button>
      </section>

      {/* Delete Account Confirmation Modal */}
      {deleteModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-light-inverse-surface/50 p-4"
        >
          <div className="flex w-full max-w-md flex-col gap-gutter-md rounded-md border border-error/30 bg-light-surface p-6 shadow-md dark:bg-dark-surface">
            <div className="flex items-center justify-between">
              <h3 id="delete-modal-title" className="font-title text-title-lg text-error">
                {t("linked.deleteModalTitle", { ns: "profile" })}
              </h3>
              <button
                type="button"
                onClick={() => setDeleteModalOpen(false)}
                aria-label={t("actions.close", { ns: "common" })}
                className="flex h-8 w-8 items-center justify-center rounded text-light-on-surface-variant hover:bg-light-surface-container dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>

            <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("linked.deleteModalDesc", { ns: "profile", email: user?.email ?? "—" })}
            </p>

            {errorMessage && (
              <div
                role="alert"
                className="rounded border border-error/20 bg-error-container px-3 py-2 font-body text-body-sm text-on-error-container"
              >
                {errorMessage}
              </div>
            )}

            <form onSubmit={(e) => void handleDeleteAccount(e)} className="flex flex-col gap-4">
              <label className="flex flex-col gap-gutter-xs">
                <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                  {t("linked.confirmPasswordLabel", { ns: "profile" })}
                </span>
                <input
                  type="password"
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={t("linked.confirmPasswordPlaceholder", { ns: "profile" })}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
                />
              </label>

              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setDeleteModalOpen(false)}
                  className="rounded border border-light-outline-variant bg-light-surface px-3.5 py-2 font-label text-label-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
                >
                  {t("actions.cancel", { ns: "common" })}
                </button>
                <button
                  type="submit"
                  disabled={deleting}
                  className="rounded bg-error px-3.5 py-2 font-label text-label-md text-on-error disabled:opacity-50"
                >
                  {deleting
                    ? t("linked.deletingBtn", { ns: "profile" })
                    : t("linked.confirmDeleteBtn", { ns: "profile" })}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
