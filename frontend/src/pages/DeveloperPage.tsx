/** Developer & Integrations Portal (`/developer`, Stitch S13): API Keys, Webhooks & OpenAPI Docs. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  Check,
  Copy,
  KeyRound,
  Plus,
  RefreshCw,
  Send,
  Trash2,
  Webhook as WebhookIcon,
} from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { listWorkspaces } from "../lib/apiClient";
import {
  createApiKey,
  createWebhook,
  deleteWebhook,
  listApiKeys,
  listWebhookDeliveries,
  listWebhooks,
  replayWebhookDelivery,
  revokeApiKey,
  testWebhook,
  updateWebhook,
} from "../lib/sharingApi";
import type { ApiKeyCreateResponse, WebhookCreateResponse } from "../schemas/sharing";

const ALL_API_SCOPES = [
  "documents:read",
  "documents:write",
  "analyses:read",
  "similarity:read",
  "reviews:read",
  "exports:create",
] as const;

const ALL_WEBHOOK_EVENTS = [
  "analysis.completed",
  "submission.flagged",
  "review.decided",
  "appeal.created",
  "appeal.resolved",
] as const;

type DevTab = "apiKeys" | "webhooks" | "docs";

export function DeveloperPage(): ReactNode {
  const { t } = useTranslation("developer");
  const qc = useQueryClient();

  const [tab, setTab] = useState<DevTab>("apiKeys");
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // API Key creation state
  const [keyName, setKeyName] = useState("");
  const [keyScopes, setKeyScopes] = useState<string[]>(["documents:read", "analyses:read"]);
  const [keyExpiresDays, setKeyExpiresDays] = useState("90");
  const [createdKey, setCreatedKey] = useState<ApiKeyCreateResponse | null>(null);

  // Webhook state
  const [selectedWsId, setSelectedWsId] = useState<string>("");
  const [whUrl, setWhUrl] = useState("");
  const [whEvents, setWhEvents] = useState<string[]>(["analysis.completed", "review.decided"]);
  const [createdWebhook, setCreatedWebhook] = useState<WebhookCreateResponse | null>(null);
  const [inspectWebhookId, setInspectWebhookId] = useState<string | null>(null);

  const workspacesQuery = useQuery({
    queryKey: ["workspaces"],
    queryFn: listWorkspaces,
  });

  useEffect(() => {
    const firstWs = workspacesQuery.data?.items[0];
    if (!selectedWsId && firstWs) {
      setSelectedWsId(firstWs.id);
    }
  }, [workspacesQuery.data, selectedWsId]);

  const apiKeysQuery = useQuery({
    queryKey: ["developer-api-keys"],
    queryFn: listApiKeys,
  });

  const webhooksQuery = useQuery({
    queryKey: ["developer-webhooks", selectedWsId],
    queryFn: () => listWebhooks(selectedWsId),
    enabled: Boolean(selectedWsId) && tab === "webhooks",
  });

  const deliveriesQuery = useQuery({
    queryKey: ["developer-webhook-deliveries", selectedWsId, inspectWebhookId],
    queryFn: () => {
      if (!inspectWebhookId) throw new Error("Missing webhook id");
      return listWebhookDeliveries(selectedWsId, inspectWebhookId);
    },
    enabled: Boolean(selectedWsId && inspectWebhookId),
  });

  const createKeyMut = useMutation({
    mutationFn: () =>
      createApiKey({
        name: keyName.trim(),
        scopes: keyScopes,
        expires_in_days: keyExpiresDays.trim() ? Number(keyExpiresDays.trim()) : null,
      }),
    onSuccess: (res) => {
      setCreatedKey(res);
      setKeyName("");
      void qc.invalidateQueries({ queryKey: ["developer-api-keys"] });
    },
  });

  const revokeKeyMut = useMutation({
    mutationFn: (id: string) => revokeApiKey(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["developer-api-keys"] });
    },
  });

  const createWhMut = useMutation({
    mutationFn: () =>
      createWebhook(selectedWsId, {
        url: whUrl.trim(),
        events: whEvents,
      }),
    onSuccess: (res) => {
      setCreatedWebhook(res);
      setWhUrl("");
      void qc.invalidateQueries({ queryKey: ["developer-webhooks", selectedWsId] });
    },
  });

  const toggleWhMut = useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) =>
      updateWebhook(selectedWsId, id, { is_active: active }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["developer-webhooks", selectedWsId] });
    },
  });

  const deleteWhMut = useMutation({
    mutationFn: (id: string) => deleteWebhook(selectedWsId, id),
    onSuccess: () => {
      if (inspectWebhookId) setInspectWebhookId(null);
      void qc.invalidateQueries({ queryKey: ["developer-webhooks", selectedWsId] });
    },
  });

  const testWhMut = useMutation({
    mutationFn: (id: string) => testWebhook(selectedWsId, id),
    onSuccess: (_res, id) => {
      setInspectWebhookId(id);
      void qc.invalidateQueries({
        queryKey: ["developer-webhook-deliveries", selectedWsId, id],
      });
    },
  });

  const replayMut = useMutation({
    mutationFn: ({ whId, delivId }: { whId: string; delivId: string }) =>
      replayWebhookDelivery(selectedWsId, whId, delivId),
    onSuccess: (_res, vars) => {
      void qc.invalidateQueries({
        queryKey: ["developer-webhook-deliveries", selectedWsId, vars.whId],
      });
    },
  });

  const copyText = async (id: string, value: string): Promise<void> => {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId(null), 2000);
    } catch {
      // Ignore clipboard unavailability
    }
  };

  const toggleScope = (scope: string): void => {
    setKeyScopes((prev) =>
      prev.includes(scope) ? prev.filter((s) => s !== scope) : [...prev, scope],
    );
  };

  const toggleEvent = (evt: string): void => {
    setWhEvents((prev) =>
      prev.includes(evt) ? prev.filter((e) => e !== evt) : [...prev, evt],
    );
  };

  const handleCreateKey = (e: FormEvent): void => {
    e.preventDefault();
    if (!keyName.trim() || keyScopes.length === 0) return;
    createKeyMut.mutate();
  };

  const handleCreateWebhook = (e: FormEvent): void => {
    e.preventDefault();
    if (!selectedWsId || !whUrl.trim() || whEvents.length === 0) return;
    createWhMut.mutate();
  };

  return (
    <section className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            {t("title")}
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{t("subtitle")}</p>
        </div>

        <nav
          aria-label="Developer sections"
          className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1 dark:border-slate-800 dark:bg-slate-900"
        >
          {(
            [
              { id: "apiKeys", icon: KeyRound, label: t("tabs.apiKeys") },
              { id: "webhooks", icon: WebhookIcon, label: t("tabs.webhooks") },
              { id: "docs", icon: BookOpen, label: t("tabs.docs") },
            ] as const
          ).map(({ id, icon: Icon, label }) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                tab === id
                  ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-white"
                  : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
              }`}
            >
              <Icon className="h-3.5 w-3.5" aria-hidden="true" />
              {label}
            </button>
          ))}
        </nav>
      </header>

      {/* ── Tab 1: Personal API Keys ──────────────────────────────────────── */}
      {tab === "apiKeys" && (
        <div className="space-y-6">
          {createdKey && (
            <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-5 dark:border-emerald-900/60 dark:bg-emerald-950/30">
              <p className="text-sm font-semibold text-emerald-900 dark:text-emerald-200">
                {t("apiKeys.secretBannerTitle")}
              </p>
              <p className="mt-1 text-xs text-emerald-800 dark:text-emerald-300">
                {t("apiKeys.secretBannerDesc")}
              </p>
              <div className="mt-3 flex items-center gap-2">
                <code className="flex-1 overflow-x-auto rounded-lg border border-emerald-200 bg-white px-3 py-2 font-mono text-xs text-slate-900 dark:border-emerald-900 dark:bg-slate-950 dark:text-slate-100">
                  {createdKey.raw_key}
                </code>
                <button
                  type="button"
                  onClick={() => void copyText("raw-api-key", createdKey.raw_key)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                >
                  {copiedId === "raw-api-key" ? (
                    <Check className="h-3.5 w-3.5" aria-hidden="true" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  {copiedId === "raw-api-key" ? t("apiKeys.copied") : t("apiKeys.copyButton")}
                </button>
              </div>
            </div>
          )}

          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              {t("apiKeys.createTitle")}
            </h2>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {t("apiKeys.description")}
            </p>
            <form onSubmit={handleCreateKey} className="mt-4 space-y-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="apikey-name"
                    className="block text-xs font-medium text-slate-700 dark:text-slate-300"
                  >
                    {t("apiKeys.nameLabel")}
                  </label>
                  <input
                    id="apikey-name"
                    type="text"
                    required
                    value={keyName}
                    onChange={(e) => setKeyName(e.target.value)}
                    placeholder={t("apiKeys.namePlaceholder")}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                  />
                </div>
                <div>
                  <label
                    htmlFor="apikey-expires"
                    className="block text-xs font-medium text-slate-700 dark:text-slate-300"
                  >
                    {t("apiKeys.expiresLabel")}
                  </label>
                  <input
                    id="apikey-expires"
                    type="number"
                    min={1}
                    max={365}
                    value={keyExpiresDays}
                    onChange={(e) => setKeyExpiresDays(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                  />
                </div>
              </div>

              <fieldset>
                <legend className="text-xs font-medium text-slate-700 dark:text-slate-300">
                  {t("apiKeys.scopesLabel")}
                </legend>
                <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {ALL_API_SCOPES.map((sc) => (
                    <label
                      key={sc}
                      className="flex items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-700 dark:border-slate-800 dark:text-slate-300"
                    >
                      <input
                        type="checkbox"
                        checked={keyScopes.includes(sc)}
                        onChange={() => toggleScope(sc)}
                        className="h-4 w-4 rounded border-slate-300 text-blue-600"
                      />
                      <span>{t(`apiKeys.scopes.${sc}`)}</span>
                    </label>
                  ))}
                </div>
              </fieldset>

              <button
                type="submit"
                disabled={createKeyMut.isPending || !keyName.trim() || keyScopes.length === 0}
                className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
              >
                <Plus className="h-4 w-4" aria-hidden="true" />
                {t("apiKeys.createButton")}
              </button>
            </form>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              {t("apiKeys.heading")}
            </h2>
            {!apiKeysQuery.data?.items.length ? (
              <p className="mt-3 text-sm text-slate-500 dark:text-slate-400">
                {t("apiKeys.empty")}
              </p>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800 dark:text-slate-400">
                      <th className="py-2 pr-4 font-semibold">{t("apiKeys.nameLabel")}</th>
                      <th className="py-2 pr-4 font-semibold">{t("apiKeys.prefixCol")}</th>
                      <th className="py-2 pr-4 font-semibold">{t("apiKeys.scopesCol")}</th>
                      <th className="py-2 pr-4 font-semibold">{t("apiKeys.lastUsedCol")}</th>
                      <th className="py-2 pr-4 font-semibold">{t("apiKeys.statusCol")}</th>
                      <th className="py-2 text-right font-semibold" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {apiKeysQuery.data.items.map((item) => (
                      <tr key={item.id}>
                        <td className="py-3 pr-4 font-medium text-slate-900 dark:text-white">
                          {item.name}
                        </td>
                        <td className="py-3 pr-4 font-mono text-slate-600 dark:text-slate-300">
                          {item.key_prefix}…
                        </td>
                        <td className="py-3 pr-4">
                          <div className="flex flex-wrap gap-1">
                            {item.scopes.map((s) => (
                              <span
                                key={s}
                                className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                              >
                                {s}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className="py-3 pr-4 text-slate-500 dark:text-slate-400">
                          {item.last_used_at
                            ? new Date(item.last_used_at).toLocaleString()
                            : t("apiKeys.neverUsed")}
                        </td>
                        <td className="py-3 pr-4">
                          {item.revoked_at ? (
                            <span className="rounded-full bg-rose-100 px-2 py-0.5 font-medium text-rose-700 dark:bg-rose-950/60 dark:text-rose-300">
                              {t("apiKeys.revoked")}
                            </span>
                          ) : (
                            <span className="rounded-full bg-emerald-100 px-2 py-0.5 font-medium text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300">
                              {t("apiKeys.active")}
                            </span>
                          )}
                        </td>
                        <td className="py-3 text-right">
                          {!item.revoked_at && (
                            <button
                              type="button"
                              onClick={() => revokeKeyMut.mutate(item.id)}
                              className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-600 hover:bg-rose-50 dark:border-rose-900/60 dark:text-rose-400"
                            >
                              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                              {t("apiKeys.revokeButton")}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── Tab 2: Workspace Webhooks ─────────────────────────────────────── */}
      {tab === "webhooks" && (
        <div className="space-y-6">
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <label
              htmlFor="webhook-workspace-select"
              className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
            >
              {t("workspaceSelect")}
            </label>
            <select
              id="webhook-workspace-select"
              value={selectedWsId}
              onChange={(e) => {
                setSelectedWsId(e.target.value);
                setInspectWebhookId(null);
              }}
              className="mt-1.5 w-full max-w-md rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
            >
              {(workspacesQuery.data?.items ?? []).map((ws) => (
                <option key={ws.id} value={ws.id}>
                  {ws.name}
                </option>
              ))}
            </select>
          </div>

          {createdWebhook && (
            <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-5 dark:border-emerald-900/60 dark:bg-emerald-950/30">
              <p className="text-sm font-semibold text-emerald-900 dark:text-emerald-200">
                {t("webhooks.secretBannerTitle")}
              </p>
              <p className="mt-1 text-xs text-emerald-800 dark:text-emerald-300">
                {t("webhooks.secretBannerDesc")}
              </p>
              <div className="mt-3 flex items-center gap-2">
                <code className="flex-1 overflow-x-auto rounded-lg border border-emerald-200 bg-white px-3 py-2 font-mono text-xs text-slate-900 dark:border-emerald-900 dark:bg-slate-950 dark:text-slate-100">
                  {createdWebhook.signing_secret}
                </code>
                <button
                  type="button"
                  onClick={() => void copyText("wh-secret", createdWebhook.signing_secret)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                >
                  {copiedId === "wh-secret" ? t("apiKeys.copied") : t("apiKeys.copyButton")}
                </button>
              </div>
            </div>
          )}

          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              {t("webhooks.createTitle")}
            </h2>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {t("webhooks.description")}
            </p>
            <form onSubmit={handleCreateWebhook} className="mt-4 space-y-4">
              <div>
                <label
                  htmlFor="webhook-url"
                  className="block text-xs font-medium text-slate-700 dark:text-slate-300"
                >
                  {t("webhooks.urlLabel")}
                </label>
                <input
                  id="webhook-url"
                  type="url"
                  required
                  value={whUrl}
                  onChange={(e) => setWhUrl(e.target.value)}
                  placeholder={t("webhooks.urlPlaceholder")}
                  className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                />
              </div>

              <fieldset>
                <legend className="text-xs font-medium text-slate-700 dark:text-slate-300">
                  {t("webhooks.eventsLabel")}
                </legend>
                <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {ALL_WEBHOOK_EVENTS.map((ev) => (
                    <label
                      key={ev}
                      className="flex items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-700 dark:border-slate-800 dark:text-slate-300"
                    >
                      <input
                        type="checkbox"
                        checked={whEvents.includes(ev)}
                        onChange={() => toggleEvent(ev)}
                        className="h-4 w-4 rounded border-slate-300 text-blue-600"
                      />
                      <span>{t(`webhooks.events.${ev}`)}</span>
                    </label>
                  ))}
                </div>
              </fieldset>

              <button
                type="submit"
                disabled={createWhMut.isPending || !selectedWsId || !whUrl.trim()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
              >
                <Plus className="h-4 w-4" aria-hidden="true" />
                {t("webhooks.createButton")}
              </button>
            </form>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              {t("webhooks.heading")}
            </h2>
            {!webhooksQuery.data?.items.length ? (
              <p className="mt-3 text-sm text-slate-500 dark:text-slate-400">
                {t("webhooks.empty")}
              </p>
            ) : (
              <ul className="mt-4 space-y-3">
                {webhooksQuery.data.items.map((wh) => (
                  <li
                    key={wh.id}
                    className="rounded-xl border border-slate-200 p-4 dark:border-slate-800"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <p className="font-mono text-xs font-semibold text-slate-900 dark:text-white">
                          {wh.url}
                        </p>
                        <div className="mt-1.5 flex flex-wrap gap-1.5">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                              wh.is_active
                                ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                                : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                            }`}
                          >
                            {wh.is_active ? t("webhooks.active") : t("webhooks.inactive")}
                          </span>
                          {wh.events.map((ev) => (
                            <span
                              key={ev}
                              className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                            >
                              {ev}
                            </span>
                          ))}
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => testWhMut.mutate(wh.id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300"
                        >
                          <Send className="h-3.5 w-3.5" aria-hidden="true" />
                          {t("webhooks.testPing")}
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setInspectWebhookId(inspectWebhookId === wh.id ? null : wh.id)
                          }
                          className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300"
                        >
                          {t("webhooks.deliveries")}
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            toggleWhMut.mutate({ id: wh.id, active: !wh.is_active })
                          }
                          className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300"
                        >
                          {t("webhooks.toggleActive")}
                        </button>
                        <button
                          type="button"
                          onClick={() => deleteWhMut.mutate(wh.id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-600 hover:bg-rose-50 dark:border-rose-900/60 dark:text-rose-400"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          {t("webhooks.delete")}
                        </button>
                      </div>
                    </div>

                    {inspectWebhookId === wh.id && (
                      <div className="mt-4 border-t border-slate-200 pt-3 dark:border-slate-800">
                        {!deliveriesQuery.data?.items.length ? (
                          <p className="text-xs text-slate-500 dark:text-slate-400">
                            {t("webhooks.deliveriesEmpty")}
                          </p>
                        ) : (
                          <ul className="space-y-2">
                            {deliveriesQuery.data.items.map((del) => (
                              <li
                                key={del.id}
                                className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs dark:bg-slate-950/60"
                              >
                                <div className="flex flex-wrap items-center gap-2">
                                  <span className="font-mono font-semibold text-slate-800 dark:text-slate-200">
                                    {del.event_type}
                                  </span>
                                  <span className="rounded-full bg-slate-200 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                                    {t(`webhooks.status.${del.status}`)}
                                  </span>
                                  {del.http_status && (
                                    <span className="font-mono text-slate-500">
                                      HTTP {del.http_status}
                                    </span>
                                  )}
                                  <span className="text-slate-500">
                                    {t("webhooks.attemptLabel", { count: del.attempt_no })}
                                  </span>
                                  {del.error_reason && (
                                    <span className="font-mono text-rose-600 dark:text-rose-400">
                                      {del.error_reason}
                                    </span>
                                  )}
                                </div>
                                <button
                                  type="button"
                                  onClick={() =>
                                    replayMut.mutate({ whId: wh.id, delivId: del.id })
                                  }
                                  className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-white dark:border-slate-700 dark:text-slate-300"
                                >
                                  <RefreshCw className="h-3 w-3" aria-hidden="true" />
                                  {t("webhooks.replay")}
                                </button>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}

      {/* ── Tab 3: Integration Docs ───────────────────────────────────────── */}
      {tab === "docs" && (
        <div className="space-y-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              {t("docs.heading")}
            </h2>
            <a
              href="/api/v1/developer/openapi.json"
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 dark:bg-blue-600 dark:hover:bg-blue-700"
            >
              <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
              {t("docs.openapiButton")}
            </a>
          </div>

          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              {t("docs.curlTitle")}
            </h3>
            <pre className="mt-2 overflow-x-auto rounded-xl bg-slate-950 p-4 font-mono text-xs text-slate-100">
{`curl -H "Authorization: Bearer $AIDETECTOR_API_KEY" \\
  https://localhost/api/v1/workspaces`}
            </pre>
          </div>

          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              {t("docs.hmacTitle")}
            </h3>
            <pre className="mt-2 overflow-x-auto rounded-xl bg-slate-950 p-4 font-mono text-xs text-slate-100">
{`import hashlib, hmac

def verify_signature(secret: str, header: str, raw_body: bytes) -> bool:
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    msg = parts["t"].encode() + b"." + raw_body
    expected = hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, parts.get("v1", ""))`}
            </pre>
          </div>
        </div>
      )}
    </section>
  );
}
