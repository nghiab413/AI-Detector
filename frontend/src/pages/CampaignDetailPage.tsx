/**
 * S04 Campaign Detail Page (`/workspaces/:wsId/campaigns/:cid`):
 * - Displays lifecycle status, schedule window, upload policies & AI/Similarity thresholds
 * - Allows Reviewer/Owner to open, close, reopen, archive, or edit campaign via 4-step Wizard
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ArrowLeft,
  CalendarDays,
  Download,
  Edit3,
  FileArchive,
  Loader2,
  Lock,
  Play,
  Square,
} from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router-dom";
import { useToast } from "../components/ToastProvider";
import { CampaignWizardModal } from "../components/campaigns/CampaignWizardModal";
import { getActiveLocale } from "../i18n";
import { formatDateTime } from "../i18n/vi";
import {
  ApiError,
  getWorkspace,
  getWorkspaceCampaign,
  listWorkspaceDocuments,
  updateWorkspaceCampaign,
} from "../lib/apiClient";
import { getCampaignColorClasses } from "../lib/calendarTz";
import { setActiveWorkspaceId, useCan } from "../lib/permissions";
import { getExportDownloadUrl, getExportStatus, requestTabularExport } from "../lib/sharingApi";
import { useAuth } from "../lib/useAuth";
import type { CampaignStatus } from "../schemas/api";
import type { ExportArtifactOut } from "../schemas/sharing";

export function CampaignDetailPage(): ReactNode {
  const { wsId = "", cid = "" } = useParams<{ wsId: string; cid: string }>();
  const { t } = useTranslation(["campaign", "common", "errors"]);
  const { isAuthenticated } = useAuth();
  const { can } = useCan();
  const { pushToast } = useToast();
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<"policy" | "submissions">("policy");
  const [wizardOpen, setWizardOpen] = useState(false);
  const [confirmArchive, setConfirmArchive] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [exportingPack, setExportingPack] = useState(false);
  const [activePackExport, setActivePackExport] = useState<ExportArtifactOut | null>(null);
  const [downloadingPack, setDownloadingPack] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const canExportPack = can("export:create", wsId);

  const packPollQuery = useQuery({
    queryKey: ["export-artifact", activePackExport?.id],
    queryFn: () => getExportStatus(activePackExport?.id ?? ""),
    enabled: Boolean(
      activePackExport &&
        (activePackExport.status === "queued" || activePackExport.status === "running"),
    ),
    refetchInterval: (q) => {
      const st = q.state.data?.status ?? activePackExport?.status;
      return st === "queued" || st === "running" ? 2000 : false;
    },
  });

  const currentPackExport = packPollQuery.data ?? activePackExport;

  const handleExportEvidencePack = async (): Promise<void> => {
    if (!wsId || !cid || exportingPack) return;
    setExportingPack(true);
    setErrorMsg(null);
    try {
      const artifact = await requestTabularExport(wsId, {
        format: "evidence_zip",
        campaign_id: cid,
        locale: getActiveLocale(),
      });
      setActivePackExport(artifact);
      pushToast({
        variant: "success",
        title: t("detail.evidencePackQueued", { ns: "campaign" }),
      });
    } catch (err: unknown) {
      setErrorMsg(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    } finally {
      setExportingPack(false);
    }
  };

  const handleDownloadEvidencePack = async (exportId: string): Promise<void> => {
    setDownloadingPack(true);
    setErrorMsg(null);
    try {
      const res = await getExportDownloadUrl(exportId);
      window.open(res.download_url, "_blank", "noopener,noreferrer");
    } catch (err: unknown) {
      setErrorMsg(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    } finally {
      setDownloadingPack(false);
    }
  };

  useEffect(() => {
    if (wsId) setActiveWorkspaceId(wsId);
  }, [wsId]);

  const wsQuery = useQuery({
    queryKey: ["workspaces", "detail", wsId],
    queryFn: () => getWorkspace(wsId),
    enabled: isAuthenticated && Boolean(wsId),
  });

  const campaignQuery = useQuery({
    queryKey: ["campaigns", "detail", wsId, cid],
    queryFn: () => getWorkspaceCampaign(wsId, cid),
    enabled: isAuthenticated && Boolean(wsId) && Boolean(cid),
  });

  const canManage = can("campaign:manage", wsId);
  const campaign = campaignQuery.data;
  const tz = wsQuery.data?.timezone ?? "Asia/Ho_Chi_Minh";

  const handleTransition = async (nextStatus: CampaignStatus): Promise<void> => {
    if (!campaign) return;
    setErrorMsg(null);
    setActionBusy(true);
    try {
      await updateWorkspaceCampaign(wsId, cid, { status: nextStatus });
      setConfirmArchive(false);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["campaigns"] }),
        queryClient.invalidateQueries({ queryKey: ["calendar"] }),
      ]);
      pushToast({ variant: "success", title: t("wizard.updatedToast", { ns: "campaign" }) });
    } catch (err: unknown) {
      setErrorMsg(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    } finally {
      setActionBusy(false);
    }
  };

  if (campaignQuery.isLoading) {
    return (
      <div
        role="status"
        className="h-52 animate-pulse rounded-md bg-light-surface-container-low dark:bg-dark-surface-container-low"
      />
    );
  }

  if (campaignQuery.isError || !campaign) {
    const errText =
      campaignQuery.error instanceof ApiError
        ? campaignQuery.error.message
        : t("codes.RESOURCE_NOT_FOUND", { ns: "errors" });
    return (
      <section className="space-y-4">
        <Link
          to="/campaigns"
          className="inline-flex items-center gap-2 font-label text-label-md text-light-primary hover:underline dark:text-dark-primary"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          <span>{t("detail.backToList", { ns: "campaign" })}</span>
        </Link>
        <div
          role="alert"
          className="rounded border border-error/25 bg-error-container px-4 py-3 font-body text-body-md text-on-error-container"
        >
          {errText}
        </div>
      </section>
    );
  }

  const cls = getCampaignColorClasses(campaign.color);

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to={`/campaigns?workspace=${encodeURIComponent(wsId)}`}
          className="inline-flex items-center gap-2 font-label text-label-md text-light-primary hover:underline dark:text-dark-primary"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          <span>{t("detail.backToList", { ns: "campaign" })}</span>
        </Link>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/calendar"
            className="inline-flex items-center gap-2 rounded border border-light-outline-variant px-3.5 py-2 font-label text-label-md hover:bg-light-surface-container-low dark:border-dark-outline-variant"
          >
            <CalendarDays className="h-4 w-4" aria-hidden="true" />
            <span>{t("detail.openInCalendar", { ns: "campaign" })}</span>
          </Link>
          {canExportPack && (
            <button
              type="button"
              disabled={exportingPack}
              onClick={() => void handleExportEvidencePack()}
              className="inline-flex items-center gap-2 rounded border border-light-outline-variant px-3.5 py-2 font-label text-label-md hover:bg-light-surface-container-low disabled:opacity-60 dark:border-dark-outline-variant"
            >
              <FileArchive className="h-4 w-4" aria-hidden="true" />
              <span>
                {exportingPack
                  ? t("detail.exportingEvidencePack", { ns: "campaign" })
                  : t("detail.exportEvidencePack", { ns: "campaign" })}
              </span>
            </button>
          )}
          {canManage && campaign.status !== "archived" && (
            <button
              type="button"
              onClick={() => setWizardOpen(true)}
              className="inline-flex items-center gap-2 rounded bg-light-primary px-4 py-2 font-label text-label-md text-light-on-primary hover:opacity-90 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              <Edit3 className="h-4 w-4" aria-hidden="true" />
              <span>{t("table.edit", { ns: "campaign" })}</span>
            </button>
          )}
        </div>
      </div>

      {/* Header card */}
      <div className={`rounded-md border border-light-outline-variant bg-light-surface p-6 dark:border-dark-outline-variant dark:bg-dark-surface ${cls.border}`}>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className={`rounded-full border px-2.5 py-0.5 font-label text-label-sm ${cls.badge}`}>
                {t(`status.${campaign.status}`, { ns: "campaign" })}
              </span>
              <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("detail.deadlineCountdown", {
                  ns: "campaign",
                  date: formatDateTime(campaign.deadline, tz),
                })}
              </span>
            </div>
            <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
              {campaign.title}
            </h1>
            {campaign.description && (
              <p className="max-w-3xl font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {campaign.description}
              </p>
            )}
          </div>
        </div>
      </div>

      {errorMsg && (
        <div
          role="alert"
          className="rounded border border-error/25 bg-error-container px-4 py-3 font-body text-body-md text-on-error-container"
        >
          {errorMsg}
        </div>
      )}

      {currentPackExport && (
        <div
          role="status"
          aria-live="polite"
          className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-indigo-200 bg-indigo-50/70 px-4 py-3 dark:border-indigo-900 dark:bg-indigo-950/40"
        >
          <div className="flex items-center gap-2 text-sm text-indigo-950 dark:text-indigo-100">
            {currentPackExport.status === "queued" || currentPackExport.status === "running" ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin text-indigo-600" aria-hidden="true" />
                <span>{t("detail.evidencePackProcessing", { ns: "campaign" })}</span>
              </>
            ) : currentPackExport.status === "completed" ? (
              <>
                <FileArchive className="h-4 w-4 text-emerald-600" aria-hidden="true" />
                <span className="font-semibold">
                  {t("detail.evidencePackReady", { ns: "campaign" })}
                </span>
              </>
            ) : (
              <span className="font-medium text-rose-700 dark:text-rose-300">
                {t("detail.evidencePackFailed", { ns: "campaign" })}
              </span>
            )}
          </div>
          {currentPackExport.status === "completed" && (
            <button
              type="button"
              disabled={downloadingPack}
              onClick={() => void handleDownloadEvidencePack(currentPackExport.id)}
              className="inline-flex items-center gap-1.5 rounded bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("detail.downloadEvidencePack", { ns: "campaign" })}</span>
            </button>
          )}
        </div>
      )}

      {/* Navigation Tabs */}
      <nav className="flex flex-wrap gap-2 border-b border-light-outline-variant pb-3 dark:border-dark-outline-variant">
        <button
          type="button"
          onClick={() => setTab("policy")}
          className={`rounded px-3.5 py-2 font-label text-label-lg ${
            tab === "policy"
              ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
              : "text-light-on-surface-variant hover:bg-light-surface-container-low"
          }`}
        >
          {t("detail.tabs.policy", { ns: "campaign" })}
        </button>
        <button
          type="button"
          onClick={() => setTab("submissions")}
          className={`rounded px-3.5 py-2 font-label text-label-lg ${
            tab === "submissions"
              ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
              : "text-light-on-surface-variant hover:bg-light-surface-container-low"
          }`}
        >
          {t("detail.tabs.submissions", { ns: "campaign" })}
        </button>
      </nav>

      {tab === "policy" ? (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-md border border-light-outline-variant bg-light-surface p-4 dark:border-dark-outline-variant dark:bg-dark-surface">
              <p className="font-label text-label-sm text-light-on-surface-variant">
                {t("wizard.fields.startAt", { ns: "campaign" })}
              </p>
              <p className="mt-1 font-label text-label-lg">
                {formatDateTime(campaign.start_at, tz)}
              </p>
            </div>
            <div className="rounded-md border border-light-outline-variant bg-light-surface p-4 dark:border-dark-outline-variant dark:bg-dark-surface">
              <p className="font-label text-label-sm text-light-on-surface-variant">
                {t("wizard.fields.deadline", { ns: "campaign" })}
              </p>
              <p className="mt-1 font-label text-label-lg">
                {formatDateTime(campaign.deadline, tz)}
              </p>
            </div>
            <div className="rounded-md border border-light-outline-variant bg-light-surface p-4 dark:border-dark-outline-variant dark:bg-dark-surface">
              <p className="font-label text-label-sm text-light-on-surface-variant">
                {t("wizard.fields.aiThreshold", { ns: "campaign" })}
              </p>
              <p className="mt-1 font-headline text-headline-md">
                {campaign.ai_flag_threshold}%
              </p>
            </div>
            <div className="rounded-md border border-light-outline-variant bg-light-surface p-4 dark:border-dark-outline-variant dark:bg-dark-surface">
              <p className="font-label text-label-sm text-light-on-surface-variant">
                {t("wizard.fields.similarityThreshold", { ns: "campaign" })}
              </p>
              <p className="mt-1 font-headline text-headline-md">
                {campaign.similarity_flag_threshold}%
              </p>
            </div>
          </div>

          <div className="rounded-md border border-light-outline-variant bg-light-surface p-5 space-y-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface">
            <p>
              {campaign.allow_late_submission
                ? t("detail.lateAllowed", {
                    ns: "campaign",
                    date: formatDateTime(campaign.end_at, tz),
                  })
                : t("detail.lateDisallowed", { ns: "campaign" })}
            </p>
            <p>
              {t("table.maxMb", { ns: "campaign", mb: campaign.max_file_size_mb })} ·{" "}
              {t("table.maxFiles", { ns: "campaign", count: campaign.max_files_per_submission })}
            </p>
            <p>
              {campaign.require_ai_disclosure
                ? t("detail.aiDisclosureRequired", { ns: "campaign" })
                : t("detail.aiDisclosureOptional", { ns: "campaign" })}
            </p>
            {campaign.blind_grading && (
              <p>{t("detail.blindGradingEnabled", { ns: "campaign" })}</p>
            )}
            <p className="text-light-on-surface-variant dark:text-dark-on-surface-variant">
              MIME: {campaign.allowed_mime_types.join(", ")}
            </p>
            <div className="flex flex-wrap gap-2 pt-1 text-xs">
              {campaign.similarity_exclude_quotes && (
                <span className="rounded-full bg-light-surface-container-low px-2.5 py-0.5 font-medium text-light-on-surface-variant dark:bg-dark-surface-container-low dark:text-dark-on-surface-variant">
                  {t("wizard.fields.excludeQuotes", { ns: "campaign" })}
                </span>
              )}
              {campaign.similarity_exclude_references && (
                <span className="rounded-full bg-light-surface-container-low px-2.5 py-0.5 font-medium text-light-on-surface-variant dark:bg-dark-surface-container-low dark:text-dark-on-surface-variant">
                  {t("wizard.fields.excludeReferences", { ns: "campaign" })}
                </span>
              )}
              <span className="rounded-full bg-light-surface-container-low px-2.5 py-0.5 font-medium text-light-on-surface-variant dark:bg-dark-surface-container-low dark:text-dark-on-surface-variant">
                {t("wizard.fields.authorSimilarityVisible", { ns: "campaign" })}:{" "}
                {campaign.similarity_author_visible
                  ? t("wizard.fields.stateOn", { ns: "campaign" })
                  : t("wizard.fields.stateOff", { ns: "campaign" })}
              </span>
            </div>
          </div>

          {canManage && (
            <div className="rounded-md border border-light-outline-variant bg-light-surface p-5 space-y-3 dark:border-dark-outline-variant dark:bg-dark-surface">
              <h2 className="font-label text-label-lg">{t("detail.lifecycle.title", { ns: "campaign" })}</h2>
              {campaign.status === "archived" ? (
                <p className="inline-flex items-center gap-2 font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
                  <Lock className="h-4 w-4" aria-hidden="true" />
                  <span>{t("detail.lifecycle.archivedNotice", { ns: "campaign" })}</span>
                </p>
              ) : (
                <div className="flex flex-wrap items-center gap-3">
                  {campaign.status === "draft" && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() => void handleTransition("open")}
                      className="inline-flex items-center gap-1.5 rounded bg-light-primary px-4 py-2 font-label text-label-md text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                    >
                      <Play className="h-4 w-4" aria-hidden="true" />
                      <span>{t("detail.lifecycle.publish", { ns: "campaign" })}</span>
                    </button>
                  )}
                  {campaign.status === "open" && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() => void handleTransition("closed")}
                      className="inline-flex items-center gap-1.5 rounded border border-light-outline-variant px-4 py-2 font-label text-label-md hover:bg-light-surface-container-low dark:border-dark-outline-variant"
                    >
                      <Square className="h-4 w-4" aria-hidden="true" />
                      <span>{t("detail.lifecycle.close", { ns: "campaign" })}</span>
                    </button>
                  )}
                  {campaign.status === "closed" && (
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() => void handleTransition("open")}
                      className="inline-flex items-center gap-1.5 rounded bg-light-primary px-4 py-2 font-label text-label-md text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                    >
                      <Play className="h-4 w-4" aria-hidden="true" />
                      <span>{t("detail.lifecycle.reopen", { ns: "campaign" })}</span>
                    </button>
                  )}
                  {!confirmArchive ? (
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() => setConfirmArchive(true)}
                      className="inline-flex items-center gap-1.5 rounded border border-rose-300 px-4 py-2 font-label text-label-md text-rose-700 hover:bg-rose-50 dark:border-rose-800 dark:text-rose-300"
                    >
                      <Archive className="h-4 w-4" aria-hidden="true" />
                      <span>{t("detail.lifecycle.archive", { ns: "campaign" })}</span>
                    </button>
                  ) : (
                    <div className="flex flex-wrap items-center gap-2 rounded border border-rose-300 bg-rose-50 px-3 py-2 dark:border-rose-800 dark:bg-rose-950/40">
                      <span className="font-body text-body-sm text-rose-800 dark:text-rose-200">
                        {t("detail.lifecycle.archiveConfirm", { ns: "campaign" })}
                      </span>
                      <button
                        type="button"
                        disabled={actionBusy}
                        onClick={() => void handleTransition("archived")}
                        className="rounded bg-rose-600 px-3 py-1 font-label text-label-sm text-white"
                      >
                        {t("actions.confirm", { ns: "common" })}
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmArchive(false)}
                        className="rounded border border-rose-300 px-3 py-1 font-label text-label-sm"
                      >
                        {t("actions.cancel", { ns: "common" })}
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-4 rounded-md border border-light-outline-variant bg-light-surface p-5 dark:border-dark-outline-variant dark:bg-dark-surface">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-title text-title-md">{t("detail.tabs.submissions", { ns: "campaign" })}</h2>
            <Link
              to={`/documents?workspace_id=${encodeURIComponent(wsId)}&campaign_id=${encodeURIComponent(cid)}`}
              className="rounded bg-light-primary px-3.5 py-1.5 font-label text-label-md text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
            >
              {t("actions.view", { ns: "common" })}
            </Link>
          </div>
          <CampaignSubmissionsPreview workspaceId={wsId} campaignId={cid} enabled={isAuthenticated} />
        </div>
      )}

      <CampaignWizardModal
        open={wizardOpen}
        workspaceId={wsId}
        workspaceTimezone={tz}
        existingCampaign={campaign}
        onClose={() => setWizardOpen(false)}
        onSaved={async () => {
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["campaigns"] }),
            queryClient.invalidateQueries({ queryKey: ["calendar"] }),
          ]);
        }}
      />
    </section>
  );
}

function CampaignSubmissionsPreview(props: {
  workspaceId: string;
  campaignId: string;
  enabled: boolean;
}): ReactNode {
  const { t } = useTranslation(["documents"]);
  const docsQuery = useQuery({
    queryKey: ["documents", "campaign-preview", props.workspaceId, props.campaignId],
    queryFn: () =>
      listWorkspaceDocuments(props.workspaceId, {
        campaign_id: props.campaignId,
        limit: 20,
      }),
    enabled: props.enabled && Boolean(props.workspaceId) && Boolean(props.campaignId),
  });

  if (docsQuery.isLoading) {
    return (
      <p className="font-body text-body-sm text-light-on-surface-variant">
        {t("versions.loading", { ns: "documents" })}
      </p>
    );
  }
  const rows = docsQuery.data?.items ?? [];
  if (rows.length === 0) {
    return (
      <p className="font-body text-body-sm text-light-on-surface-variant">
        {t("empty.title", { ns: "documents" })}
      </p>
    );
  }
  return (
    <ul className="divide-y divide-light-outline-variant dark:divide-dark-outline-variant">
      {rows.map((doc) => (
        <li key={doc.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
          <div>
            <p className="font-body text-body-md font-medium">{doc.title}</p>
            <p className="font-body text-body-sm text-light-on-surface-variant">
              {doc.owner_name ?? doc.owner_id} ·{" "}
              {t("badges.version", { ns: "documents", no: doc.current_version?.version_no ?? 1 })}
            </p>
          </div>
          <span className="rounded-full bg-neutral-container px-2.5 py-0.5 font-label text-label-sm text-on-neutral-container">
            {t(`status.${doc.submission_status}`, { ns: "documents" })}
          </span>
        </li>
      ))}
    </ul>
  );
}
