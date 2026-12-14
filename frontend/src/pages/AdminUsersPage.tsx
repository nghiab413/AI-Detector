/** Stitch S14 Admin User & Role Management Page (`/admin/users`). */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ChevronLeft, ChevronRight, Lock, LogOut, Shield, Unlock } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { useToast } from "../components/ToastProvider";
import { translateErrorCode } from "../i18n/vi";
import {
  fetchAdminUserActivity,
  fetchAdminUsers,
  forceLogoutAdminUser,
  updateAdminUserRole,
  updateAdminUserStatus,
} from "../lib/adminApi";
import { ApiError } from "../lib/apiClient";

const PAGE_SIZE = 25;

export function AdminUsersPage(): ReactNode {
  const { t } = useTranslation(["admin", "common", "errors"]);
  const { pushToast } = useToast();
  const qc = useQueryClient();

  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [page, setPage] = useState(0);
  const [activeUserId, setActiveUserId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const usersQuery = useQuery({
    queryKey: ["admin-users", search, roleFilter, page],
    queryFn: () =>
      fetchAdminUsers({
        search: search.trim() || undefined,
        system_role: roleFilter || undefined,
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      }),
  });

  const activityQuery = useQuery({
    queryKey: ["admin-user-activity", activeUserId],
    queryFn: () => {
      if (!activeUserId) throw new Error("Missing userId");
      return fetchAdminUserActivity(activeUserId);
    },
    enabled: Boolean(activeUserId),
  });

  const handleMutationError = (err: unknown): void => {
    const msg =
      err instanceof ApiError
        ? translateErrorCode(err.code, err.message)
        : t("unknown", { ns: "errors" });
    setActionError(msg);
    pushToast({ variant: "error", title: msg });
  };

  const statusMut = useMutation({
    mutationFn: ({ id, is_active }: { id: string; is_active: boolean }) =>
      updateAdminUserStatus(id, { is_active }),
    onSuccess: () => {
      setActionError(null);
      pushToast({ variant: "success", title: t("settings.savedToast") });
      void qc.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: handleMutationError,
  });

  const roleMut = useMutation({
    mutationFn: ({ id, system_role }: { id: string; system_role: "admin" | "user" }) =>
      updateAdminUserRole(id, { system_role }),
    onSuccess: () => {
      setActionError(null);
      pushToast({ variant: "success", title: t("settings.savedToast") });
      void qc.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: handleMutationError,
  });

  const logoutMut = useMutation({
    mutationFn: (id: string) => forceLogoutAdminUser(id),
    onSuccess: () => {
      setActionError(null);
      pushToast({ variant: "success", title: t("users.forceLogout") });
      void qc.invalidateQueries({ queryKey: ["admin-user-activity", activeUserId] });
    },
    onError: handleMutationError,
  });

  const total = usersQuery.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <section className="mx-auto max-w-6xl space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          {t("users.title")}
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{t("users.subtitle")}</p>
      </header>

      {(actionError || usersQuery.isError) && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-200"
        >
          {actionError ??
            (usersQuery.error instanceof ApiError
              ? usersQuery.error.message
              : t("unknown", { ns: "errors" }))}
        </div>
      )}

      <div className="flex flex-wrap gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <input
          type="search"
          aria-label={t("users.searchPlaceholder")}
          placeholder={t("users.searchPlaceholder")}
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(0);
          }}
          className="min-w-64 flex-1 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
        />
        <select
          aria-label={t("users.roleCol")}
          value={roleFilter}
          onChange={(e) => {
            setRoleFilter(e.target.value);
            setPage(0);
          }}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
        >
          <option value="">{t("users.roleAll")}</option>
          <option value="admin">{t("users.roleAdmin")}</option>
          <option value="user">{t("users.roleUser")}</option>
        </select>
      </div>

      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900">
        {usersQuery.isLoading ? (
          <div role="status" className="space-y-2 p-4">
            <div className="h-8 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
            <div className="h-8 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
          </div>
        ) : !usersQuery.data?.items.length ? (
          <p className="p-6 text-sm text-slate-500 dark:text-slate-400">{t("users.empty")}</p>
        ) : (
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800 dark:text-slate-400">
                <th className="px-4 py-3 font-semibold">{t("users.emailCol")}</th>
                <th className="px-4 py-3 font-semibold">{t("users.roleCol")}</th>
                <th className="px-4 py-3 font-semibold">{t("users.statusCol")}</th>
                <th className="px-4 py-3 font-semibold">{t("users.workspacesCol")}</th>
                <th className="px-4 py-3 font-semibold">{t("users.lastLoginCol")}</th>
                <th className="px-4 py-3 text-right font-semibold">{t("users.actionsCol")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {usersQuery.data.items.map((u) => (
                <tr key={u.id}>
                  <td className="px-4 py-3">
                    <p className="font-semibold text-slate-900 dark:text-white">{u.email}</p>
                    {u.display_name && (
                      <p className="text-[11px] text-slate-500 dark:text-slate-400">
                        {u.display_name}
                      </p>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    <span className="rounded-full bg-indigo-100 px-2 py-0.5 font-medium text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300">
                      {u.system_role}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <span
                      className={`rounded-full px-2 py-0.5 font-medium ${
                        u.is_active
                          ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                          : "bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                      }`}
                    >
                      {u.is_active ? t("users.statusActive") : t("users.statusLocked")}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-slate-600 dark:text-slate-300">
                    {u.workspace_count}
                  </td>
                  <td className="px-4 py-3 text-slate-500 dark:text-slate-400">
                    {u.last_login_at
                      ? new Date(u.last_login_at).toLocaleString()
                      : t("users.never")}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="inline-flex flex-wrap justify-end gap-1.5">
                      <button
                        type="button"
                        onClick={() => statusMut.mutate({ id: u.id, is_active: !u.is_active })}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200"
                      >
                        {u.is_active ? (
                          <Lock className="h-3 w-3" aria-hidden="true" />
                        ) : (
                          <Unlock className="h-3 w-3" aria-hidden="true" />
                        )}
                        {u.is_active ? t("users.lockButton") : t("users.unlockButton")}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          roleMut.mutate({
                            id: u.id,
                            system_role: u.system_role === "admin" ? "user" : "admin",
                          })
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200"
                      >
                        <Shield className="h-3 w-3" aria-hidden="true" />
                        {u.system_role === "admin" ? t("users.makeUser") : t("users.makeAdmin")}
                      </button>
                      <button
                        type="button"
                        onClick={() => logoutMut.mutate(u.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-amber-200 px-2 py-1 text-[11px] font-medium text-amber-700 hover:bg-amber-50 dark:border-amber-900/60 dark:text-amber-300"
                      >
                        <LogOut className="h-3 w-3" aria-hidden="true" />
                        {t("users.forceLogout")}
                      </button>
                      <button
                        type="button"
                        onClick={() => setActiveUserId(activeUserId === u.id ? null : u.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-blue-200 px-2 py-1 text-[11px] font-medium text-blue-700 hover:bg-blue-50 dark:border-blue-900/60 dark:text-blue-300"
                      >
                        <Activity className="h-3 w-3" aria-hidden="true" />
                        {t("users.activityButton")}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {total > PAGE_SIZE && (
        <div className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-400">
          <span className="tabular-nums">
            {page + 1} / {totalPages} ({total})
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 font-semibold disabled:opacity-40 dark:border-slate-700"
            >
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
              {t("actions.prev", { ns: "common" })}
            </button>
            <button
              type="button"
              disabled={page + 1 >= totalPages}
              onClick={() => setPage((p) => p + 1)}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 font-semibold disabled:opacity-40 dark:border-slate-700"
            >
              {t("actions.next", { ns: "common" })}
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      )}

      {activeUserId && activityQuery.data && (
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            {t("users.activityTitle")}
          </h2>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
            {t("users.activeSessions", { count: activityQuery.data.active_sessions_count })} ·{" "}
            {t("users.activeApiKeys", { count: activityQuery.data.active_api_keys_count })}
          </p>
          <ul className="mt-3 divide-y divide-slate-100 text-xs dark:divide-slate-800">
            {activityQuery.data.recent_logins.map((ev) => (
              <li key={ev.id} className="flex items-center justify-between py-2">
                <span className="font-mono text-slate-800 dark:text-slate-200">
                  {ev.method} · {ev.outcome} · {ev.device_summary ?? "-"}
                </span>
                <span className="text-slate-500 dark:text-slate-400">
                  {new Date(ev.created_at).toLocaleString()}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
