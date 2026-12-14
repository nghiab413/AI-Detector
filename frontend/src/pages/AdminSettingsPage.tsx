/** Stitch S14 Dynamic System Settings Page (`/admin/settings`) with dangerous-change confirmation. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Save } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { translateErrorCode } from "../i18n/vi";
import { fetchSystemSettings, updateSystemSetting } from "../lib/adminApi";
import { ApiError } from "../lib/apiClient";
import type { SystemSettingItemOut } from "../schemas/admin";

const DANGEROUS_KEYS = new Set([
  "registration_enabled",
  "max_upload_size_mb",
  "banned_extensions",
]);

const CATEGORIES = [
  "registration_upload",
  "thresholds",
  "quotas_retention",
  "email",
] as const;

export function AdminSettingsPage(): ReactNode {
  const { t } = useTranslation(["admin", "errors"]);
  const qc = useQueryClient();

  const [drafts, setDrafts] = useState<Record<string, unknown>>({});
  const [confirmItem, setConfirmItem] = useState<{ key: string; value: unknown } | null>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const settingsQuery = useQuery({
    queryKey: ["admin-system-settings"],
    queryFn: fetchSystemSettings,
  });

  const updateMut = useMutation({
    mutationFn: ({ key, value }: { key: string; value: unknown }) =>
      updateSystemSetting(key, value),
    onSuccess: (updated) => {
      setConfirmItem(null);
      setErrorMsg(null);
      setSavedNotice(updated.key);
      void qc.invalidateQueries({ queryKey: ["admin-system-settings"] });
      window.setTimeout(() => setSavedNotice(null), 2500);
    },
    onError: (err: unknown) => {
      setConfirmItem(null);
      setErrorMsg(
        err instanceof ApiError
          ? translateErrorCode(err.code, err.message)
          : t("unknown", { ns: "errors" }),
      );
    },
  });

  const getDraftValue = (item: SystemSettingItemOut): unknown =>
    item.key in drafts ? drafts[item.key] : item.value;

  const parseForSave = (item: SystemSettingItemOut, raw: unknown): unknown => {
    if (item.value_type === "int") return Number(raw);
    if (item.value_type === "bool") return Boolean(raw);
    if (item.value_type === "string_list") {
      if (Array.isArray(raw)) return raw;
      return String(raw ?? "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    }
    return String(raw ?? "");
  };

  const requestSave = (item: SystemSettingItemOut): void => {
    const parsed = parseForSave(item, getDraftValue(item));
    if (DANGEROUS_KEYS.has(item.key)) {
      setConfirmItem({ key: item.key, value: parsed });
      return;
    }
    updateMut.mutate({ key: item.key, value: parsed });
  };

  const items = settingsQuery.data?.items ?? [];

  return (
    <section className="mx-auto max-w-5xl space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          {t("settings.title")}
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          {t("settings.subtitle", { max: settingsQuery.data?.nginx_max_body_mb ?? 50 })}
        </p>
      </header>

      {(errorMsg || settingsQuery.isError) && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-200"
        >
          {errorMsg ??
            (settingsQuery.error instanceof ApiError
              ? settingsQuery.error.message
              : t("unknown", { ns: "errors" }))}
        </div>
      )}

      {savedNotice && (
        <div
          role="status"
          className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-300"
        >
          {t("settings.savedToast")} ({savedNotice})
        </div>
      )}

      {CATEGORIES.map((cat) => {
        const group = items.filter((it) => it.category === cat);
        if (group.length === 0) return null;
        return (
          <div
            key={cat}
            className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900"
          >
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              {t(`settings.categories.${cat}`)}
            </h2>
            <div className="mt-4 divide-y divide-slate-100 dark:divide-slate-800">
              {group.map((item) => {
                const val = getDraftValue(item);
                return (
                  <div
                    key={item.key}
                    className="flex flex-wrap items-center justify-between gap-4 py-3.5"
                  >
                    <div className="min-w-56 flex-1">
                      <label
                        htmlFor={`setting-${item.key}`}
                        className="font-mono text-xs font-semibold text-slate-900 dark:text-white"
                      >
                        {item.key}
                      </label>
                      {item.value_type === "string_list" && (
                        <p className="text-[11px] text-slate-500 dark:text-slate-400">
                          {t("settings.listHint")}
                        </p>
                      )}
                    </div>

                    <div className="flex items-center gap-2">
                      {item.value_type === "bool" ? (
                        <input
                          id={`setting-${item.key}`}
                          type="checkbox"
                          checked={Boolean(val)}
                          onChange={(e) =>
                            setDrafts((prev) => ({ ...prev, [item.key]: e.target.checked }))
                          }
                          className="h-4 w-4 rounded border-slate-300 text-blue-600"
                        />
                      ) : item.value_type === "int" ? (
                        <input
                          id={`setting-${item.key}`}
                          type="number"
                          value={String(val ?? "")}
                          onChange={(e) =>
                            setDrafts((prev) => ({ ...prev, [item.key]: e.target.value }))
                          }
                          className="w-28 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                        />
                      ) : (
                        <input
                          id={`setting-${item.key}`}
                          type="text"
                          value={Array.isArray(val) ? val.join(", ") : String(val ?? "")}
                          onChange={(e) =>
                            setDrafts((prev) => ({ ...prev, [item.key]: e.target.value }))
                          }
                          className="w-64 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                        />
                      )}

                      <button
                        type="button"
                        disabled={updateMut.isPending}
                        onClick={() => requestSave(item)}
                        className="inline-flex items-center gap-1 rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
                      >
                        <Save className="h-3.5 w-3.5" aria-hidden="true" />
                        {t("settings.saveButton")}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        );
      })}

      {confirmItem && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="confirm-setting-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
        >
          <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center gap-2.5 text-amber-600 dark:text-amber-400">
              <AlertTriangle className="h-5 w-5" aria-hidden="true" />
              <h2 id="confirm-setting-title" className="text-base font-bold">
                {t("settings.confirmDangerousTitle")}
              </h2>
            </div>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
              {t("settings.confirmDangerousDesc", { key: confirmItem.key })}
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmItem(null)}
                className="rounded-xl border border-slate-300 px-3.5 py-2 text-xs font-semibold text-slate-700 dark:border-slate-700 dark:text-slate-200"
              >
                {t("settings.cancelButton")}
              </button>
              <button
                type="button"
                onClick={() => updateMut.mutate(confirmItem)}
                className="rounded-xl bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-amber-700"
              >
                {t("settings.confirmButton")}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
