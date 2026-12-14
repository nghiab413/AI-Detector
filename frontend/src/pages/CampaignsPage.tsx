/**
 * S04 Campaigns List Page (`/campaigns`):
 * - Syncs workspace & status filters with URL search params (`?workspace=...&status=...`)
 * - Strictly RBAC-gated actions (Reviewer/Owner creates/edits; Author/Guest views allowed statuses)
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarDays, Edit3, Eye, FolderKanban, Plus, Search } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { CampaignWizardModal } from "../components/campaigns/CampaignWizardModal";
import { formatDateTime } from "../i18n/vi";
import { listWorkspaceCampaigns, listWorkspaces } from "../lib/apiClient";
import { getCampaignColorClasses } from "../lib/calendarTz";
import { setActiveWorkspaceId, useCan } from "../lib/permissions";
import { useAuth } from "../lib/useAuth";
import type { CampaignOut, CampaignStatus } from "../schemas/api";

const STATUS_TABS: readonly ("all" | CampaignStatus)[] = [
  "all",
  "open",
  "draft",
  "closed",
  "archived",
];

export function CampaignsPage(): ReactNode {
  const { t } = useTranslation(["campaign", "common", "errors"]);
  const { isAuthenticated } = useAuth();
  const { can, memberships, activeWorkspaceId } = useCan();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();

  const urlWs = searchParams.get("workspace");
  const urlStatus = searchParams.get("status") ?? "all";
  const effectiveWsId =
    urlWs && memberships.some((m) => m.workspace_id === urlWs)
      ? urlWs
      : (activeWorkspaceId ?? memberships[0]?.workspace_id ?? "");
  const statusFilter: "all" | CampaignStatus = STATUS_TABS.includes(
    urlStatus as "all" | CampaignStatus,
  )
    ? (urlStatus as "all" | CampaignStatus)
    : "all";

  const [searchText, setSearchText] = useState("");
  const [wizardOpen, setWizardOpen] = useState(false);
  const [editingCampaign, setEditingCampaign] = useState<CampaignOut | null>(null);

  useEffect(() => {
    if (effectiveWsId) setActiveWorkspaceId(effectiveWsId);
  }, [effectiveWsId]);

  const workspacesQuery = useQuery({
    queryKey: ["workspaces", "list"],
    queryFn: listWorkspaces,
    enabled: isAuthenticated,
  });

  const campaignsQuery = useQuery({
    queryKey: ["campaigns", "list", effectiveWsId, statusFilter],
    queryFn: () =>
      listWorkspaceCampaigns(effectiveWsId, {
        status: statusFilter === "all" ? undefined : statusFilter,
        limit: 100,
        offset: 0,
      }),
    enabled: isAuthenticated && Boolean(effectiveWsId),
  });

  const canManage = effectiveWsId ? can("campaign:manage", effectiveWsId) : false;
  const activeWs = (workspacesQuery.data?.items ?? []).find((w) => w.id === effectiveWsId);

  const visibleStatuses = canManage
    ? STATUS_TABS
    : (["all", "open", "closed"] as const);

  const items = (campaignsQuery.data?.items ?? []).filter((c) => {
    if (!searchText.trim()) return true;
    return c.title.toLowerCase().includes(searchText.trim().toLowerCase());
  });

  const updateFilterParams = (nextWs: string, nextStatus: string): void => {
    const next = new URLSearchParams();
    if (nextWs) next.set("workspace", nextWs);
    if (nextStatus && nextStatus !== "all") next.set("status", nextStatus);
    setSearchParams(next, { replace: true });
  };

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
            {t("title", { ns: "campaign" })}
          </h1>
          <p className="mt-1 font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("subtitle", { ns: "campaign" })}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Link
            to="/calendar"
            className="inline-flex items-center gap-2 rounded border border-light-outline-variant bg-light-surface px-3.5 py-2 font-label text-label-md text-light-on-surface hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
          >
            <CalendarDays className="h-4 w-4" aria-hidden="true" />
            <span>{t("detail.openInCalendar", { ns: "campaign" })}</span>
          </Link>

          {canManage && effectiveWsId && (
            <button
              type="button"
              onClick={() => {
                setEditingCampaign(null);
                setWizardOpen(true);
              }}
              className="inline-flex items-center gap-2 rounded bg-light-primary px-4 py-2 font-label text-label-md text-light-on-primary hover:opacity-90 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              <span>{t("createButton", { ns: "campaign" })}</span>
            </button>
          )}
        </div>
      </div>

      {/* Filters Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-light-outline-variant bg-light-surface p-3.5 dark:border-dark-outline-variant dark:bg-dark-surface">
        <div className="flex flex-wrap items-center gap-1.5">
          {visibleStatuses.map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => updateFilterParams(effectiveWsId, st)}
              className={`rounded-full px-3 py-1.5 font-label text-label-md transition ${
                statusFilter === st
                  ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                  : "text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant"
              }`}
            >
              {t(`status.${st}`, { ns: "campaign" })}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {memberships.length > 0 && (
            <select
              aria-label={t("workspaceSelector", { ns: "campaign" })}
              value={effectiveWsId}
              onChange={(e) => {
                setActiveWorkspaceId(e.target.value);
                updateFilterParams(e.target.value, statusFilter);
              }}
              className="rounded border border-light-outline-variant bg-light-surface px-3 py-1.5 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
            >
              {memberships.map((m) => (
                <option key={m.workspace_id} value={m.workspace_id}>
                  {m.workspace_name}
                </option>
              ))}
            </select>
          )}

          <div className="relative">
            <Search
              className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-light-on-surface-variant"
              aria-hidden="true"
            />
            <input
              type="search"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              placeholder={t("searchPlaceholder", { ns: "campaign" })}
              className="rounded border border-light-outline-variant bg-light-surface py-1.5 pr-3 pl-9 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
            />
          </div>
        </div>
      </div>

      {/* Table / Empty state */}
      {!effectiveWsId ? (
        <div className="rounded-md border border-dashed border-light-outline-variant p-10 text-center dark:border-dark-outline-variant">
          <FolderKanban className="mx-auto h-10 w-10 text-light-on-surface-variant" aria-hidden="true" />
          <p className="mt-3 font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("noWorkspaces", { ns: "campaign" })}
          </p>
        </div>
      ) : campaignsQuery.isLoading ? (
        <div role="status" className="h-44 animate-pulse rounded-md bg-light-surface-container-low dark:bg-dark-surface-container-low" />
      ) : items.length === 0 ? (
        <div className="rounded-md border border-dashed border-light-outline-variant p-10 text-center dark:border-dark-outline-variant">
          <FolderKanban className="mx-auto h-10 w-10 text-light-on-surface-variant" aria-hidden="true" />
          <p className="mt-3 font-label text-label-lg text-light-on-surface dark:text-dark-on-surface">
            {t("emptyTitle", { ns: "campaign" })}
          </p>
          <p className="mt-1 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("emptyHint", { ns: "campaign" })}
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-md border border-light-outline-variant bg-light-surface dark:border-dark-outline-variant dark:bg-dark-surface">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-light-outline-variant bg-light-surface-container-low font-label text-label-sm text-light-on-surface-variant dark:border-dark-outline-variant dark:bg-dark-surface-container-low dark:text-dark-on-surface-variant">
                <th className="px-4 py-3">{t("table.name", { ns: "campaign" })}</th>
                <th className="px-4 py-3">{t("table.window", { ns: "campaign" })}</th>
                <th className="px-4 py-3">{t("table.policy", { ns: "campaign" })}</th>
                <th className="px-4 py-3">{t("table.autoScan", { ns: "campaign" })}</th>
                <th className="px-4 py-3">{t("table.status", { ns: "campaign" })}</th>
                <th className="px-4 py-3 text-right">{t("table.actions", { ns: "campaign" })}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-light-outline-variant dark:divide-dark-outline-variant">
              {items.map((item) => {
                const cls = getCampaignColorClasses(item.color);
                const tz = activeWs?.timezone ?? "Asia/Ho_Chi_Minh";
                return (
                  <tr
                    key={item.id}
                    className="hover:bg-light-surface-container-low/60 dark:hover:bg-dark-surface-container-low/60"
                  >
                    <td className="px-4 py-3.5">
                      <Link
                        to={`/workspaces/${item.workspace_id}/campaigns/${item.id}`}
                        className="inline-flex items-center gap-2.5 font-label text-label-lg text-light-on-surface hover:text-light-primary dark:text-dark-on-surface dark:hover:text-dark-primary"
                      >
                        <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${cls.dot}`} />
                        <span>{item.title}</span>
                      </Link>
                    </td>
                    <td className="px-4 py-3.5 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                      <div>
                        {formatDateTime(item.start_at, tz)} → {formatDateTime(item.deadline, tz)}
                      </div>
                      <div className="text-xs opacity-80">
                        {formatDateTime(item.end_at, tz)}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                      <div>
                        {t("table.maxMb", { ns: "campaign", mb: item.max_file_size_mb })} ·{" "}
                        {t("table.maxFiles", { ns: "campaign", count: item.max_files_per_submission })}
                      </div>
                      <div className="text-xs">
                        {t("table.thresholds", {
                          ns: "campaign",
                          ai: item.ai_flag_threshold,
                          sim: item.similarity_flag_threshold,
                        })}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 font-label text-label-sm">
                      <span
                        className={`inline-block rounded-full px-2.5 py-0.5 ${
                          item.auto_scan
                            ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
                            : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                        }`}
                      >
                        {item.auto_scan
                          ? t("table.autoScanOn", { ns: "campaign" })
                          : t("table.autoScanOff", { ns: "campaign" })}
                      </span>
                    </td>
                    <td className="px-4 py-3.5">
                      <span className={`inline-block rounded-full border px-2.5 py-0.5 font-label text-label-sm ${cls.badge}`}>
                        {t(`status.${item.status}`, { ns: "campaign" })}
                      </span>
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <Link
                          to={`/workspaces/${item.workspace_id}/campaigns/${item.id}`}
                          className="inline-flex items-center gap-1 rounded border border-light-outline-variant px-2.5 py-1 font-label text-label-sm hover:bg-light-surface-container-low dark:border-dark-outline-variant"
                        >
                          <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>{t("table.openDetail", { ns: "campaign" })}</span>
                        </Link>
                        {canManage && item.status !== "archived" && (
                          <button
                            type="button"
                            onClick={() => {
                              setEditingCampaign(item);
                              setWizardOpen(true);
                            }}
                            className="inline-flex items-center gap-1 rounded border border-light-outline-variant px-2.5 py-1 font-label text-label-sm hover:bg-light-surface-container-low dark:border-dark-outline-variant"
                          >
                            <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>{t("table.edit", { ns: "campaign" })}</span>
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {effectiveWsId && (
        <CampaignWizardModal
          open={wizardOpen}
          workspaceId={effectiveWsId}
          workspaceTimezone={activeWs?.timezone ?? "Asia/Ho_Chi_Minh"}
          defaultAiThreshold={activeWs?.default_ai_flag_threshold ?? 70}
          defaultSimilarityThreshold={activeWs?.default_similarity_flag_threshold ?? 40}
          existingCampaign={editingCampaign}
          onClose={() => setWizardOpen(false)}
          onSaved={async () => {
            await queryClient.invalidateQueries({ queryKey: ["campaigns"] });
            await queryClient.invalidateQueries({ queryKey: ["calendar"] });
          }}
        />
      )}
    </section>
  );
}
