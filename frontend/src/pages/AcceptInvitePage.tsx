/**
 * Phase 5 Workspace Email Invitation Claim Page (`/workspaces/accept-invite?token=...`).
 */

import { AlertCircle, Loader2, LogIn } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useToast } from "../components/ToastProvider";
import {
  acceptWorkspaceInvite,
  ApiError,
  fetchCurrentUser,
} from "../lib/apiClient";
import { setActiveWorkspaceId } from "../lib/permissions";
import { useAuth } from "../lib/useAuth";

export function AcceptInvitePage(): ReactNode {
  const { t } = useTranslation(["workspace", "errors"]);
  const [params] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { pushToast } = useToast();
  const { isAuthenticated, initialized } = useAuth();

  const token = params.get("token");
  const claimedRef = useRef(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!initialized || !isAuthenticated || !token || claimedRef.current) {
      return;
    }
    claimedRef.current = true;
    const run = async (): Promise<void> => {
      try {
        const res = await acceptWorkspaceInvite({ token });
        await fetchCurrentUser();
        setActiveWorkspaceId(res.workspace.id);
        pushToast({
          variant: "success",
          title: t("joinModal.joinedToast", {
            ns: "workspace",
            name: res.workspace.name,
          }),
        });
        navigate(`/workspaces/${res.workspace.id}`, { replace: true });
      } catch (err: unknown) {
        setErrorMessage(
          err instanceof ApiError
            ? err.message
            : t("codes.INVITE_EXHAUSTED_OR_EXPIRED", { ns: "errors" }),
        );
      }
    };
    void run();
  }, [initialized, isAuthenticated, navigate, pushToast, t, token]);

  if (!initialized) {
    return (
      <div className="mx-auto flex max-w-md flex-col items-center gap-3 py-16 text-center">
        <Loader2 className="h-8 w-8 animate-spin text-light-primary" aria-hidden="true" />
        <p className="font-body text-body-md">{t("acceptInvite.loadingTitle", { ns: "workspace" })}</p>
      </div>
    );
  }

  if (!isAuthenticated) {
    return (
      <section className="mx-auto flex max-w-md flex-col items-center gap-4 rounded-md border border-light-outline-variant bg-light-surface p-8 text-center shadow-sm dark:border-dark-outline-variant dark:bg-dark-surface">
        <LogIn className="h-8 w-8 text-light-primary" aria-hidden="true" />
        <h1 className="font-headline text-headline-md text-light-on-surface dark:text-dark-on-surface">
          {t("acceptInvite.signInTitle", { ns: "workspace" })}
        </h1>
        <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
          {t("acceptInvite.signInDesc", { ns: "workspace" })}
        </p>
        <Link
          to="/login"
          state={{ from: `${location.pathname}${location.search}` }}
          className="rounded bg-light-primary px-5 py-2.5 font-label text-label-lg text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
        >
          {t("acceptInvite.signInBtn", { ns: "workspace" })}
        </Link>
      </section>
    );
  }

  if (!token || errorMessage) {
    return (
      <section className="mx-auto flex max-w-md flex-col items-center gap-4 rounded-md border border-error/30 bg-light-surface p-8 text-center shadow-sm dark:bg-dark-surface">
        <AlertCircle className="h-9 w-9 text-error" aria-hidden="true" />
        <h1 className="font-headline text-headline-md text-light-on-surface dark:text-dark-on-surface">
          {t("acceptInvite.errorTitle", { ns: "workspace" })}
        </h1>
        <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
          {errorMessage || t("codes.INVITE_EXHAUSTED_OR_EXPIRED", { ns: "errors" })}
        </p>
        <Link
          to="/workspaces"
          className="rounded bg-light-primary px-5 py-2.5 font-label text-label-lg text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
        >
          {t("acceptInvite.backToWorkspaces", { ns: "workspace" })}
        </Link>
      </section>
    );
  }

  return (
    <div className="mx-auto flex max-w-md flex-col items-center gap-3 py-16 text-center">
      <Loader2 className="h-9 w-9 animate-spin text-light-primary" aria-hidden="true" />
      <h1 className="font-headline text-headline-md">{t("acceptInvite.loadingTitle", { ns: "workspace" })}</h1>
      <p className="font-body text-body-md text-light-on-surface-variant">
        {t("acceptInvite.loadingDesc", { ns: "workspace" })}
      </p>
    </div>
  );
}
