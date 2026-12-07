/**
 * Phase 5 Workspace Directory Page: list user workspaces, create new workspace,
 * or join an existing workspace using a shareable invite code.
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, KeyRound, Plus, ShieldCheck, Users, X } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router-dom";
import { useToast } from "../components/ToastProvider";
import {
  acceptWorkspaceInvite,
  ApiError,
  createWorkspace,
  fetchCurrentUser,
  listWorkspaces,
} from "../lib/apiClient";
import { setActiveWorkspaceId } from "../lib/permissions";
import { useAuth } from "../lib/useAuth";
import type { WorkspaceSummary, WorkspaceType } from "../schemas/api";

export function WorkspacesPage(): ReactNode {
  const { t } = useTranslation(["workspace", "common", "errors"]);
  const { user, isAuthenticated } = useAuth();
  const { pushToast } = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [createOpen, setCreateOpen] = useState(false);
  const [joinOpen, setJoinOpen] = useState(false);

  const [wsName, setWsName] = useState("");
  const [wsSlug, setWsSlug] = useState("");
  const [wsType, setWsType] = useState<WorkspaceType>("class");
  const [wsTimezone, setWsTimezone] = useState("Asia/Ho_Chi_Minh");
  const [wsDesc, setWsDesc] = useState("");
  const [creating, setCreating] = useState(false);

  const [joinCode, setJoinCode] = useState("");
  const [joining, setJoining] = useState(false);
  const [modalError, setModalError] = useState<string | null>(null);

  const wsQuery = useQuery({
    queryKey: ["workspaces", "list"],
    queryFn: listWorkspaces,
    enabled: isAuthenticated,
  });

  const canCreate = Boolean(user?.email_verified_at);
  const items = wsQuery.data?.items ?? [];

  const handleCreate = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    setModalError(null);
    setCreating(true);
    try {
      const created = await createWorkspace({
        name: wsName.trim(),
        slug: wsSlug.trim() || undefined,
        workspace_type: wsType,
        timezone: wsTimezone.trim() || "Asia/Ho_Chi_Minh",
        description: wsDesc.trim() || undefined,
      });
      await Promise.all([
        fetchCurrentUser(),
        queryClient.invalidateQueries({ queryKey: ["workspaces"] }),
      ]);
      setActiveWorkspaceId(created.id);
      setCreateOpen(false);
      setWsName("");
      setWsSlug("");
      setWsDesc("");
      pushToast({
        variant: "success",
        title: t("createModal.createdToast", { ns: "workspace" }),
      });
      navigate(`/workspaces/${created.id}`);
    } catch (err: unknown) {
      setModalError(
        err instanceof ApiError
          ? err.details[0]?.message || err.message
          : t("unknown", { ns: "errors" }),
      );
    } finally {
      setCreating(false);
    }
  };

  const handleJoin = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    setModalError(null);
    setJoining(true);
    try {
      const res = await acceptWorkspaceInvite({ code: joinCode.trim() });
      await Promise.all([
        fetchCurrentUser(),
        queryClient.invalidateQueries({ queryKey: ["workspaces"] }),
      ]);
      setActiveWorkspaceId(res.workspace.id);
      setJoinOpen(false);
      setJoinCode("");
      pushToast({
        variant: "success",
        title: t("joinModal.joinedToast", {
          ns: "workspace",
          name: res.workspace.name,
        }),
      });
      navigate(`/workspaces/${res.workspace.id}`);
    } catch (err: unknown) {
      setModalError(
        err instanceof ApiError
          ? err.details[0]?.message || err.message
          : t("unknown", { ns: "errors" }),
      );
    } finally {
      setJoining(false);
    }
  };

  const renderRoleLabel = (ws: WorkspaceSummary): string => {
    if (ws.my_is_owner) return t("roles.owner", { ns: "workspace" });
    return t(`roles.${ws.my_role}`, { ns: "workspace" });
  };

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-gutter-lg pb-12">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
            {t("title", { ns: "workspace" })}
          </h1>
          <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("subtitle", { ns: "workspace" })}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-gutter-sm">
          <button
            type="button"
            onClick={() => {
              setModalError(null);
              setJoinOpen(true);
            }}
            className="inline-flex items-center gap-gutter-xs rounded border border-light-outline bg-light-surface px-4 py-2 font-label text-label-lg text-light-on-surface shadow-xs hover:bg-light-surface-container-low dark:border-dark-outline dark:bg-dark-surface dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
          >
            <KeyRound className="h-4 w-4" aria-hidden="true" />
            <span>{t("joinButton", { ns: "workspace" })}</span>
          </button>

          <button
            type="button"
            disabled={!canCreate}
            onClick={() => {
              setModalError(null);
              setCreateOpen(true);
            }}
            className="inline-flex items-center gap-gutter-xs rounded bg-light-primary px-4 py-2 font-label text-label-lg text-light-on-primary shadow-sm disabled:cursor-not-allowed disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            <span>{t("createButton", { ns: "workspace" })}</span>
          </button>
        </div>
      </header>

      {!canCreate && (
        <div
          role="note"
          className="flex flex-wrap items-center justify-between gap-3 rounded border border-warning/30 bg-warning-container px-4 py-3 text-on-warning-container"
        >
          <p className="font-body text-body-md">
            {t("verifyEmailWarning", { ns: "workspace" })}
          </p>
          <Link
            to="/settings?tab=profile"
            className="rounded border border-warning/40 px-3 py-1 font-label text-label-md hover:underline"
          >
            {t("goVerify", { ns: "workspace" })}
          </Link>
        </div>
      )}

      {items.length === 0 ? (
        <section className="flex flex-col items-center gap-3 rounded-md border border-dashed border-light-outline-variant bg-light-surface p-10 text-center dark:border-dark-outline-variant dark:bg-dark-surface">
          <Building2
            className="h-10 w-10 text-light-on-surface-variant dark:text-dark-on-surface-variant"
            aria-hidden="true"
          />
          <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
            {t("emptyTitle", { ns: "workspace" })}
          </h2>
          <p className="max-w-md font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("emptyDesc", { ns: "workspace" })}
          </p>
        </section>
      ) : (
        <div className="grid grid-cols-1 gap-gutter-md md:grid-cols-2 lg:grid-cols-3">
          {items.map((ws) => (
            <article
              key={ws.id}
              className="flex flex-col justify-between gap-4 rounded-md border border-light-outline-variant bg-light-surface p-5 shadow-xs transition hover:border-light-primary/60 dark:border-dark-outline-variant dark:bg-dark-surface"
            >
              <div className="flex flex-col gap-2">
                <div className="flex items-start justify-between gap-2">
                  <span className="rounded bg-light-secondary-container px-2.5 py-0.5 font-label text-label-sm text-light-on-secondary-container dark:bg-dark-secondary-container dark:text-dark-on-secondary-container">
                    {t(`types.${ws.workspace_type}`, { ns: "workspace" })}
                  </span>
                  <span className="inline-flex items-center gap-1 rounded-full bg-info-container px-2.5 py-0.5 font-label text-label-sm text-on-info-container">
                    {ws.my_is_owner && <ShieldCheck className="h-3 w-3" aria-hidden="true" />}
                    {renderRoleLabel(ws)}
                  </span>
                </div>

                <h2 className="font-title text-title-lg text-light-on-surface dark:text-dark-on-surface">
                  {ws.name}
                </h2>
                <p className="font-mono text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                  /{ws.slug}
                </p>
                {ws.description && (
                  <p className="line-clamp-2 font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                    {ws.description}
                  </p>
                )}
              </div>

              <div className="flex items-center justify-between border-t border-light-outline-variant pt-3 dark:border-dark-outline-variant">
                <span className="inline-flex items-center gap-1.5 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                  <Users className="h-4 w-4" aria-hidden="true" />
                  {t("membersCount", { ns: "workspace", count: ws.member_count })}
                </span>
                <Link
                  to={`/workspaces/${ws.id}`}
                  onClick={() => setActiveWorkspaceId(ws.id)}
                  className="font-label text-label-lg text-light-primary hover:underline dark:text-dark-primary"
                >
                  {t("openWorkspace", { ns: "workspace" })}
                </Link>
              </div>
            </article>
          ))}
        </div>
      )}

      {/* Create Workspace Modal */}
      {createOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="create-ws-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-xs"
        >
          <form
            onSubmit={(e) => void handleCreate(e)}
            className="flex w-full max-w-lg flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xl dark:border-dark-outline-variant dark:bg-dark-surface"
          >
            <div className="flex items-center justify-between">
              <h2
                id="create-ws-title"
                className="font-title text-title-lg text-light-on-surface dark:text-dark-on-surface"
              >
                {t("createModal.title", { ns: "workspace" })}
              </h2>
              <button
                type="button"
                aria-label={t("actions.close", { ns: "common" })}
                onClick={() => setCreateOpen(false)}
                className="rounded p-1.5 text-light-on-surface-variant hover:bg-light-surface-container-low"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>

            {modalError && (
              <div
                role="alert"
                className="rounded border border-error/20 bg-error-container px-3 py-2 font-body text-body-sm text-on-error-container"
              >
                {modalError}
              </div>
            )}

            <label className="flex flex-col gap-1">
              <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                {t("createModal.nameLabel", { ns: "workspace" })}
              </span>
              <input
                type="text"
                required
                minLength={2}
                maxLength={120}
                value={wsName}
                onChange={(e) => setWsName(e.target.value)}
                placeholder={t("createModal.namePlaceholder", { ns: "workspace" })}
                className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
              />
            </label>

            <div className="grid grid-cols-1 gap-gutter-sm sm:grid-cols-2">
              <label className="flex flex-col gap-1">
                <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                  {t("createModal.typeLabel", { ns: "workspace" })}
                </span>
                <select
                  value={wsType}
                  onChange={(e) => setWsType(e.target.value as WorkspaceType)}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                >
                  <option value="class">{t("types.class", { ns: "workspace" })}</option>
                  <option value="department">{t("types.department", { ns: "workspace" })}</option>
                  <option value="team">{t("types.team", { ns: "workspace" })}</option>
                </select>
              </label>

              <label className="flex flex-col gap-1">
                <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                  {t("createModal.timezoneLabel", { ns: "workspace" })}
                </span>
                <input
                  type="text"
                  value={wsTimezone}
                  onChange={(e) => setWsTimezone(e.target.value)}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                />
              </label>
            </div>

            <label className="flex flex-col gap-1">
              <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                {t("createModal.slugLabel", { ns: "workspace" })}
              </span>
              <input
                type="text"
                value={wsSlug}
                onChange={(e) => setWsSlug(e.target.value)}
                placeholder={t("createModal.slugPlaceholder", { ns: "workspace" })}
                className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-mono text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
              />
            </label>

            <label className="flex flex-col gap-1">
              <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                {t("createModal.descLabel", { ns: "workspace" })}
              </span>
              <textarea
                rows={3}
                value={wsDesc}
                onChange={(e) => setWsDesc(e.target.value)}
                placeholder={t("createModal.descPlaceholder", { ns: "workspace" })}
                className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
              />
            </label>

            <div className="flex justify-end gap-gutter-sm pt-2">
              <button
                type="button"
                onClick={() => setCreateOpen(false)}
                className="rounded border border-light-outline-variant px-4 py-2 font-label text-label-lg"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="submit"
                disabled={creating}
                className="rounded bg-light-primary px-4 py-2 font-label text-label-lg text-light-on-primary disabled:opacity-60 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {creating
                  ? t("createModal.submitting", { ns: "workspace" })
                  : t("createModal.submit", { ns: "workspace" })}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Join by Invite Code Modal */}
      {joinOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="join-ws-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-xs"
        >
          <form
            onSubmit={(e) => void handleJoin(e)}
            className="flex w-full max-w-md flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xl dark:border-dark-outline-variant dark:bg-dark-surface"
          >
            <div className="flex items-center justify-between">
              <h2
                id="join-ws-title"
                className="font-title text-title-lg text-light-on-surface dark:text-dark-on-surface"
              >
                {t("joinModal.title", { ns: "workspace" })}
              </h2>
              <button
                type="button"
                aria-label={t("actions.close", { ns: "common" })}
                onClick={() => setJoinOpen(false)}
                className="rounded p-1.5 text-light-on-surface-variant hover:bg-light-surface-container-low"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>

            {modalError && (
              <div
                role="alert"
                className="rounded border border-error/20 bg-error-container px-3 py-2 font-body text-body-sm text-on-error-container"
              >
                {modalError}
              </div>
            )}

            <label className="flex flex-col gap-1">
              <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                {t("joinModal.codeLabel", { ns: "workspace" })}
              </span>
              <input
                type="text"
                required
                minLength={6}
                maxLength={32}
                value={joinCode}
                onChange={(e) => setJoinCode(e.target.value)}
                placeholder={t("joinModal.codePlaceholder", { ns: "workspace" })}
                className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-mono text-body-md uppercase dark:border-dark-outline-variant dark:bg-dark-surface"
              />
              <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("joinModal.codeHint", { ns: "workspace" })}
              </span>
            </label>

            <div className="flex justify-end gap-gutter-sm pt-2">
              <button
                type="button"
                onClick={() => setJoinOpen(false)}
                className="rounded border border-light-outline-variant px-4 py-2 font-label text-label-lg"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="submit"
                disabled={joining}
                className="rounded bg-light-primary px-4 py-2 font-label text-label-lg text-light-on-primary disabled:opacity-60 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {joining
                  ? t("joinModal.submitting", { ns: "workspace" })
                  : t("joinModal.submit", { ns: "workspace" })}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
