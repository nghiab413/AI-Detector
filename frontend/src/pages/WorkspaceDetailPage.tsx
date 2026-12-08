/**
 * Phase 5 Workspace Detail Page:
 * - Overview (metadata, cover banner, default AI/Similarity thresholds, cross-matching badge)
 * - Members & Invites (role-gated directory filter, role update, ownership transfer, email/code invites)
 * - Settings (owner/reviewer configuration, cover image EXIF-safe upload, owner-only archive)
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Copy,
  KeyRound,
  LogOut,
  Mail,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Upload,
  UserMinus,
} from "lucide-react";
import { type ChangeEvent, type FormEvent, type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useToast } from "../components/ToastProvider";
import { CampaignWizardModal } from "../components/campaigns/CampaignWizardModal";
import { ReferenceLibraryTab } from "../components/workspaces/ReferenceLibraryTab";
import { formatDateTime } from "../i18n/vi";
import {
  ApiError,
  archiveWorkspace,
  completeWorkspaceCoverUpload,
  createWorkspaceInvite,
  deleteWorkspaceCover,
  fetchCurrentUser,
  getWorkspace,
  initWorkspaceCoverUpload,
  leaveWorkspace,
  listWorkspaceCampaigns,
  listWorkspaceInvites,
  listWorkspaceMembers,
  removeWorkspaceMember,
  revokeWorkspaceInvite,
  rotateWorkspaceInviteCode,
  transferWorkspaceOwnership,
  updateWorkspace,
  updateWorkspaceMemberRole,
} from "../lib/apiClient";
import { setActiveWorkspaceId, useCan } from "../lib/permissions";
import { putFileWithProgress } from "../lib/uploadClient";
import { useAuth } from "../lib/useAuth";
import type { WorkspaceRole, WorkspaceType } from "../schemas/api";

type WorkspaceTab = "overview" | "campaigns" | "references" | "members" | "settings";

export function WorkspaceDetailPage(): ReactNode {
  const { wsId = "" } = useParams<{ wsId: string }>();
  const { t } = useTranslation(["workspace", "common", "errors"]);
  const { pushToast } = useToast();
  const { user, isAuthenticated } = useAuth();
  const { can } = useCan();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<WorkspaceTab>("overview");
  const [campaignWizardOpen, setCampaignWizardOpen] = useState(false);
  const [roleFilter, setRoleFilter] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Invite forms state
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteEmailRole, setInviteEmailRole] = useState<WorkspaceRole>("author");
  const [codeRole, setCodeRole] = useState<WorkspaceRole>("author");
  const [codeMaxUses, setCodeMaxUses] = useState(30);
  const [codeExpiryHours, setCodeExpiryHours] = useState(168);
  const [revealedCode, setRevealedCode] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState(false);

  // Settings form state
  const [editName, setEditName] = useState("");
  const [editType, setEditType] = useState<WorkspaceType>("team");
  const [editDesc, setEditDesc] = useState("");
  const [editTimezone, setEditTimezone] = useState("Asia/Ho_Chi_Minh");
  const [editCrossMatch, setEditCrossMatch] = useState(false);
  const [editAiThresh, setEditAiThresh] = useState(70);
  const [editSimThresh, setEditSimThresh] = useState(40);
  const [editRetention, setEditRetention] = useState(30);
  const [archiveConfirmOpen, setArchiveConfirmOpen] = useState(false);

  useEffect(() => {
    if (wsId) setActiveWorkspaceId(wsId);
  }, [wsId]);

  const detailQuery = useQuery({
    queryKey: ["workspaces", "detail", wsId],
    queryFn: () => getWorkspace(wsId),
    enabled: isAuthenticated && Boolean(wsId),
  });

  useEffect(() => {
    const ws = detailQuery.data;
    if (!ws) return;
    setEditName(ws.name);
    setEditType(ws.workspace_type);
    setEditDesc(ws.description ?? "");
    setEditTimezone(ws.timezone);
    setEditCrossMatch(ws.allow_cross_workspace_matching);
    setEditAiThresh(ws.default_ai_flag_threshold);
    setEditSimThresh(ws.default_similarity_flag_threshold);
    setEditRetention(ws.retention_days);
  }, [detailQuery.data]);

  const canReadMembers = can("member:read", wsId);
  const canReadCampaigns = can("campaign:read", wsId);
  const canManageCampaigns = can("campaign:manage", wsId);
  const canReadReferences = can("reference:read", wsId);
  const canManageMembers = can("member:manage", wsId);
  const canInviteMembers = can("member:invite", wsId);
  const canUpdateWorkspace = can("workspace:update", wsId);
  const canDeleteWorkspace = can("workspace:delete", wsId);
  const canTransferOwner = can("workspace:owner_transfer", wsId);

  const campaignsQuery = useQuery({
    queryKey: ["campaigns", "workspaceTab", wsId],
    queryFn: () => listWorkspaceCampaigns(wsId, { limit: 50, offset: 0 }),
    enabled: isAuthenticated && Boolean(wsId) && tab === "campaigns" && canReadCampaigns,
  });

  const membersQuery = useQuery({
    queryKey: ["workspaces", "members", wsId, roleFilter, searchQuery],
    queryFn: () =>
      listWorkspaceMembers(wsId, {
        role: (roleFilter || undefined) as WorkspaceRole | undefined,
        q: searchQuery || undefined,
        limit: 50,
        offset: 0,
      }),
    enabled: isAuthenticated && Boolean(wsId) && tab === "members" && canReadMembers,
  });

  const invitesQuery = useQuery({
    queryKey: ["workspaces", "invites", wsId],
    queryFn: () => listWorkspaceInvites(wsId, false),
    enabled: isAuthenticated && Boolean(wsId) && tab === "members" && canInviteMembers,
  });

  const ws = detailQuery.data;
  const members = membersQuery.data?.items ?? [];
  const invites = invitesQuery.data?.items ?? [];

  const handleLeave = async (): Promise<void> => {
    setErrorMessage(null);
    setBusyAction(true);
    try {
      await leaveWorkspace(wsId);
      await Promise.all([
        fetchCurrentUser(),
        queryClient.invalidateQueries({ queryKey: ["workspaces"] }),
      ]);
      pushToast({
        variant: "success",
        title: t("detail.members.leftToast", { ns: "workspace" }),
      });
      navigate("/workspaces", { replace: true });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    } finally {
      setBusyAction(false);
    }
  };

  const handleRoleChange = async (uid: string, nextRole: WorkspaceRole): Promise<void> => {
    setErrorMessage(null);
    try {
      await updateWorkspaceMemberRole(wsId, uid, nextRole);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["workspaces", "members", wsId] }),
        fetchCurrentUser(),
      ]);
      pushToast({
        variant: "success",
        title: t("detail.members.roleUpdatedToast", { ns: "workspace" }),
      });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    }
  };

  const handleRemoveMember = async (uid: string): Promise<void> => {
    setErrorMessage(null);
    try {
      await removeWorkspaceMember(wsId, uid);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["workspaces", "members", wsId] }),
        queryClient.invalidateQueries({ queryKey: ["workspaces", "detail", wsId] }),
      ]);
      pushToast({
        variant: "success",
        title: t("detail.members.removedToast", { ns: "workspace" }),
      });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    }
  };

  const handleTransferOwnership = async (uid: string): Promise<void> => {
    setErrorMessage(null);
    try {
      await transferWorkspaceOwnership(wsId, uid);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["workspaces", "members", wsId] }),
        queryClient.invalidateQueries({ queryKey: ["workspaces", "detail", wsId] }),
        fetchCurrentUser(),
      ]);
      pushToast({
        variant: "success",
        title: t("detail.members.transferredToast", { ns: "workspace" }),
      });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    }
  };

  const handleSendEmailInvite = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    setErrorMessage(null);
    setBusyAction(true);
    try {
      await createWorkspaceInvite(wsId, {
        invite_type: "email",
        target_email: inviteEmail.trim(),
        role: inviteEmailRole,
      });
      await queryClient.invalidateQueries({ queryKey: ["workspaces", "invites", wsId] });
      pushToast({
        variant: "success",
        title: t("detail.invites.emailSentToast", { ns: "workspace", email: inviteEmail.trim() }),
      });
      setInviteEmail("");
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    } finally {
      setBusyAction(false);
    }
  };

  const handleGenerateCode = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    setErrorMessage(null);
    setBusyAction(true);
    try {
      const created = await createWorkspaceInvite(wsId, {
        invite_type: "code",
        role: codeRole,
        max_uses: codeMaxUses,
        expires_in_hours: codeExpiryHours,
      });
      setRevealedCode(created.invite_code ?? null);
      await queryClient.invalidateQueries({ queryKey: ["workspaces", "invites", wsId] });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    } finally {
      setBusyAction(false);
    }
  };

  const handleRotateCode = async (inviteId: string): Promise<void> => {
    setErrorMessage(null);
    try {
      const rotated = await rotateWorkspaceInviteCode(wsId, inviteId);
      setRevealedCode(rotated.invite_code ?? null);
      await queryClient.invalidateQueries({ queryKey: ["workspaces", "invites", wsId] });
      pushToast({
        variant: "success",
        title: t("detail.invites.rotatedToast", { ns: "workspace" }),
      });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    }
  };

  const handleRevokeInvite = async (inviteId: string): Promise<void> => {
    setErrorMessage(null);
    try {
      await revokeWorkspaceInvite(wsId, inviteId);
      await queryClient.invalidateQueries({ queryKey: ["workspaces", "invites", wsId] });
      pushToast({
        variant: "success",
        title: t("detail.invites.revokedToast", { ns: "workspace" }),
      });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    }
  };

  const handleSaveSettings = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    setErrorMessage(null);
    setBusyAction(true);
    try {
      await updateWorkspace(wsId, {
        name: editName.trim(),
        workspace_type: editType,
        description: editDesc.trim() || null,
        timezone: editTimezone.trim(),
        allow_cross_workspace_matching: editCrossMatch,
        default_ai_flag_threshold: editAiThresh,
        default_similarity_flag_threshold: editSimThresh,
        retention_days: editRetention,
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["workspaces"] }),
        fetchCurrentUser(),
      ]);
      pushToast({
        variant: "success",
        title: t("detail.settings.savedToast", { ns: "workspace" }),
      });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    } finally {
      setBusyAction(false);
    }
  };

  const handleCoverUpload = async (e: ChangeEvent<HTMLInputElement>): Promise<void> => {
    const file = e.target.files?.[0];
    if (!file) return;
    setErrorMessage(null);
    try {
      const mime = file.type as "image/jpeg" | "image/png" | "image/webp";
      const presign = await initWorkspaceCoverUpload(wsId, {
        content_type: mime,
        size_bytes: file.size,
      });
      await putFileWithProgress({
        uploadUrl: presign.upload_url,
        headers: presign.headers,
        file,
        onProgress: () => undefined,
      });
      await completeWorkspaceCoverUpload(wsId, presign.object_key);
      await queryClient.invalidateQueries({ queryKey: ["workspaces", "detail", wsId] });
      pushToast({
        variant: "success",
        title: t("detail.settings.coverQueuedToast", { ns: "workspace" }),
      });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    }
  };

  const handleDeleteCover = async (): Promise<void> => {
    setErrorMessage(null);
    try {
      await deleteWorkspaceCover(wsId);
      await queryClient.invalidateQueries({ queryKey: ["workspaces", "detail", wsId] });
      pushToast({
        variant: "success",
        title: t("detail.settings.coverDeletedToast", { ns: "workspace" }),
      });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    }
  };

  const handleArchiveWorkspace = async (): Promise<void> => {
    setErrorMessage(null);
    setBusyAction(true);
    try {
      await archiveWorkspace(wsId);
      await Promise.all([
        fetchCurrentUser(),
        queryClient.invalidateQueries({ queryKey: ["workspaces"] }),
      ]);
      pushToast({
        variant: "success",
        title: t("detail.settings.deletedToast", { ns: "workspace" }),
      });
      navigate("/workspaces", { replace: true });
    } catch (err: unknown) {
      setErrorMessage(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    } finally {
      setBusyAction(false);
    }
  };

  const handleCopyCode = async (): Promise<void> => {
    if (!revealedCode) return;
    await navigator.clipboard?.writeText(revealedCode);
    pushToast({
      variant: "success",
      title: t("detail.invites.copiedToast", { ns: "workspace" }),
    });
  };

  if (detailQuery.isLoading || !ws) {
    return (
      <div className="py-12 text-center font-body text-body-md text-light-on-surface-variant">
        {t("shell.loadingPage", { ns: "common" })}
      </div>
    );
  }

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-gutter-lg pb-12">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-col gap-1">
          <Link
            to="/workspaces"
            className="inline-flex items-center gap-1 font-label text-label-md text-light-primary hover:underline dark:text-dark-primary"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
            <span>{t("detail.backToList", { ns: "workspace" })}</span>
          </Link>
          <div className="flex flex-wrap items-center gap-2.5 pt-1">
            <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
              {ws.name}
            </h1>
            <span className="rounded bg-light-secondary-container px-2.5 py-0.5 font-label text-label-sm text-light-on-secondary-container dark:bg-dark-secondary-container dark:text-dark-on-secondary-container">
              {t(`types.${ws.workspace_type}`, { ns: "workspace" })}
            </span>
            <span className="inline-flex items-center gap-1 rounded-full bg-info-container px-2.5 py-0.5 font-label text-label-sm text-on-info-container">
              {ws.my_is_owner && <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />}
              {ws.my_is_owner
                ? t("roles.owner", { ns: "workspace" })
                : t(`roles.${ws.my_role}`, { ns: "workspace" })}
            </span>
          </div>
          {ws.description && (
            <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {ws.description}
            </p>
          )}
        </div>

        <button
          type="button"
          disabled={busyAction}
          onClick={() => void handleLeave()}
          className="inline-flex items-center gap-1.5 rounded border border-light-outline-variant px-3.5 py-2 font-label text-label-md text-light-on-surface hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:text-dark-on-surface"
        >
          <LogOut className="h-4 w-4" aria-hidden="true" />
          <span>{t("detail.members.leaveBtn", { ns: "workspace" })}</span>
        </button>
      </div>

      {ws.cover_url && (
        <div className="overflow-hidden rounded-md border border-light-outline-variant dark:border-dark-outline-variant">
          <img
            src={ws.cover_url}
            alt={ws.name}
            className="h-44 w-full object-cover"
          />
        </div>
      )}

      {errorMessage && (
        <div
          role="alert"
          className="rounded border border-error/20 bg-error-container px-4 py-3 font-body text-body-md text-on-error-container"
        >
          {errorMessage}
        </div>
      )}

      {/* Navigation Tabs */}
      <nav className="flex flex-wrap gap-2 border-b border-light-outline-variant pb-3 dark:border-dark-outline-variant">
        <button
          type="button"
          onClick={() => setTab("overview")}
          className={`rounded px-3.5 py-2 font-label text-label-lg ${
            tab === "overview"
              ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
              : "text-light-on-surface-variant hover:bg-light-surface-container-low"
          }`}
        >
          {t("detail.tabs.overview", { ns: "workspace" })}
        </button>
        {canReadCampaigns && (
          <button
            type="button"
            onClick={() => setTab("campaigns")}
            className={`rounded px-3.5 py-2 font-label text-label-lg ${
              tab === "campaigns"
                ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                : "text-light-on-surface-variant hover:bg-light-surface-container-low"
            }`}
          >
            {t("detail.tabs.campaigns", { ns: "workspace" })}
          </button>
        )}
        {canReadReferences && (
          <button
            type="button"
            onClick={() => setTab("references")}
            className={`rounded px-3.5 py-2 font-label text-label-lg ${
              tab === "references"
                ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                : "text-light-on-surface-variant hover:bg-light-surface-container-low"
            }`}
          >
            {t("detail.tabs.references", { ns: "workspace" })}
          </button>
        )}
        {canReadMembers && (
          <button
            type="button"
            onClick={() => setTab("members")}
            className={`rounded px-3.5 py-2 font-label text-label-lg ${
              tab === "members"
                ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                : "text-light-on-surface-variant hover:bg-light-surface-container-low"
            }`}
          >
            {t("detail.tabs.members", { ns: "workspace" })}
          </button>
        )}
        {canUpdateWorkspace && (
          <button
            type="button"
            onClick={() => setTab("settings")}
            className={`rounded px-3.5 py-2 font-label text-label-lg ${
              tab === "settings"
                ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                : "text-light-on-surface-variant hover:bg-light-surface-container-low"
            }`}
          >
            {t("detail.tabs.settings", { ns: "workspace" })}
          </button>
        )}
      </nav>

      {/* OVERVIEW TAB */}
      {tab === "overview" && (
        <div className="flex flex-col gap-gutter-md">
          <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-md border border-light-outline-variant bg-light-surface p-4 dark:border-dark-outline-variant dark:bg-dark-surface">
              <p className="font-label text-label-sm text-light-on-surface-variant">
                {t("detail.overview.aiThreshold", { ns: "workspace" })}
              </p>
              <p className="mt-1 font-headline text-headline-md">
                {ws.default_ai_flag_threshold}%
              </p>
            </div>
            <div className="rounded-md border border-light-outline-variant bg-light-surface p-4 dark:border-dark-outline-variant dark:bg-dark-surface">
              <p className="font-label text-label-sm text-light-on-surface-variant">
                {t("detail.overview.similarityThreshold", { ns: "workspace" })}
              </p>
              <p className="mt-1 font-headline text-headline-md">
                {ws.default_similarity_flag_threshold}%
              </p>
            </div>
            <div className="rounded-md border border-light-outline-variant bg-light-surface p-4 dark:border-dark-outline-variant dark:bg-dark-surface">
              <p className="font-label text-label-sm text-light-on-surface-variant">
                {t("detail.overview.retentionDays", { ns: "workspace" })}
              </p>
              <p className="mt-1 font-headline text-headline-md">
                {t("detail.overview.retentionValue", { ns: "workspace", days: ws.retention_days })}
              </p>
            </div>
            <div className="rounded-md border border-light-outline-variant bg-light-surface p-4 dark:border-dark-outline-variant dark:bg-dark-surface">
              <p className="font-label text-label-sm text-light-on-surface-variant">
                {t("detail.overview.crossMatching", { ns: "workspace" })}
              </p>
              <p className="mt-1 font-title text-title-sm">
                {ws.allow_cross_workspace_matching
                  ? t("detail.overview.crossEnabled", { ns: "workspace" })
                  : t("detail.overview.crossDisabled", { ns: "workspace" })}
              </p>
            </div>
          </div>

          <p className="rounded border border-info/20 bg-info-container px-4 py-3 font-body text-body-sm text-on-info-container">
            {t("detail.overview.phase6Hint", { ns: "workspace" })}
          </p>
        </div>
      )}

      {/* CAMPAIGNS TAB */}
      {tab === "campaigns" && canReadCampaigns && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Link
              to={`/campaigns?workspace=${encodeURIComponent(wsId)}`}
              className="font-label text-label-md text-light-primary hover:underline dark:text-dark-primary"
            >
              {t("title", { ns: "campaign" })} →
            </Link>
            {canManageCampaigns && (
              <button
                type="button"
                onClick={() => setCampaignWizardOpen(true)}
                className="rounded bg-light-primary px-4 py-2 font-label text-label-md text-light-on-primary hover:opacity-90 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {t("createButton", { ns: "campaign" })}
              </button>
            )}
          </div>

          {campaignsQuery.isLoading ? (
            <div role="status" className="h-32 animate-pulse rounded-md bg-light-surface-container-low" />
          ) : (campaignsQuery.data?.items ?? []).length === 0 ? (
            <div className="rounded-md border border-dashed border-light-outline-variant p-8 text-center dark:border-dark-outline-variant">
              <p className="font-label text-label-lg">{t("emptyTitle", { ns: "campaign" })}</p>
              <p className="mt-1 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("emptyHint", { ns: "campaign" })}
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {(campaignsQuery.data?.items ?? []).map((item) => (
                <Link
                  key={item.id}
                  to={`/workspaces/${item.workspace_id}/campaigns/${item.id}`}
                  className="rounded-md border border-light-outline-variant bg-light-surface p-4 hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface dark:hover:bg-dark-surface-container-low"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-label text-label-lg">{item.title}</span>
                    <span className="rounded-full border border-light-outline-variant px-2 py-0.5 text-xs">
                      {t(`status.${item.status}`, { ns: "campaign" })}
                    </span>
                  </div>
                  <p className="mt-1 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                    {formatDateTime(item.start_at, ws.timezone)} →{" "}
                    {formatDateTime(item.deadline, ws.timezone)}
                  </p>
                </Link>
              ))}
            </div>
          )}

          <CampaignWizardModal
            open={campaignWizardOpen}
            workspaceId={wsId}
            workspaceTimezone={ws.timezone}
            defaultAiThreshold={ws.default_ai_flag_threshold}
            defaultSimilarityThreshold={ws.default_similarity_flag_threshold}
            onClose={() => setCampaignWizardOpen(false)}
            onSaved={async () => {
              await queryClient.invalidateQueries({ queryKey: ["campaigns"] });
              await queryClient.invalidateQueries({ queryKey: ["calendar"] });
            }}
          />
        </div>
      )}

      {/* REFERENCE LIBRARY TAB (Reviewer / Owner / Admin) */}
      {tab === "references" && canReadReferences && (
        <ReferenceLibraryTab workspaceId={wsId} />
      )}

      {/* MEMBERS & INVITES TAB */}
      {tab === "members" && canReadMembers && (
        <div className="flex flex-col gap-gutter-lg">
          {/* Invite Creators (Reviewer & Owner only) */}
          {canInviteMembers && (
            <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
              <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
                {t("detail.invites.title", { ns: "workspace" })}
              </h2>

              {revealedCode && (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded border border-success/30 bg-success-container px-4 py-3 text-on-success-container">
                  <div>
                    <p className="font-label text-label-sm">
                      {t("detail.invites.oneTimeRevealTitle", { ns: "workspace" })}
                    </p>
                    <p className="font-mono text-title-md tracking-wider">{revealedCode}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleCopyCode()}
                    className="inline-flex items-center gap-1.5 rounded border border-success/40 px-3 py-1.5 font-label text-label-md"
                  >
                    <Copy className="h-4 w-4" aria-hidden="true" />
                    <span>{t("detail.invites.copyCode", { ns: "workspace" })}</span>
                  </button>
                </div>
              )}

              <div className="grid grid-cols-1 gap-gutter-md lg:grid-cols-2">
                {/* Email Invite Form */}
                <form
                  onSubmit={(e) => void handleSendEmailInvite(e)}
                  className="flex flex-col gap-3 rounded border border-light-outline-variant p-4 dark:border-dark-outline-variant"
                >
                  <div className="flex items-center gap-2 font-label text-label-lg">
                    <Mail className="h-4 w-4" aria-hidden="true" />
                    <span>{t("detail.invites.emailTitle", { ns: "workspace" })}</span>
                  </div>
                  <input
                    type="email"
                    required
                    value={inviteEmail}
                    onChange={(e) => setInviteEmail(e.target.value)}
                    placeholder={t("detail.invites.emailPlaceholder", { ns: "workspace" })}
                    className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                  />
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <select
                      aria-label={t("detail.invites.roleLabel", { ns: "workspace" })}
                      value={inviteEmailRole}
                      onChange={(e) => setInviteEmailRole(e.target.value as WorkspaceRole)}
                      className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                    >
                      <option value="author">Author</option>
                      <option value="reviewer">Reviewer</option>
                      <option value="member">Member</option>
                      <option value="guest">Guest</option>
                    </select>
                    <button
                      type="submit"
                      disabled={busyAction}
                      className="rounded bg-light-primary px-4 py-2 font-label text-label-md text-light-on-primary disabled:opacity-60 dark:bg-dark-primary dark:text-dark-on-primary"
                    >
                      {t("detail.invites.sendEmailBtn", { ns: "workspace" })}
                    </button>
                  </div>
                </form>

                {/* Shareable Invite Code Generator */}
                <form
                  onSubmit={(e) => void handleGenerateCode(e)}
                  className="flex flex-col gap-3 rounded border border-light-outline-variant p-4 dark:border-dark-outline-variant"
                >
                  <div className="flex items-center gap-2 font-label text-label-lg">
                    <KeyRound className="h-4 w-4" aria-hidden="true" />
                    <span>{t("detail.invites.codeTitle", { ns: "workspace" })}</span>
                  </div>
                  <div className="grid grid-cols-3 gap-2">
                    <select
                      aria-label={t("detail.invites.roleLabel", { ns: "workspace" })}
                      value={codeRole}
                      onChange={(e) => setCodeRole(e.target.value as WorkspaceRole)}
                      className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-2 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                    >
                      <option value="author">Author</option>
                      <option value="reviewer">Reviewer</option>
                      <option value="member">Member</option>
                      <option value="guest">Guest</option>
                    </select>
                    <input
                      type="number"
                      min={1}
                      max={500}
                      value={codeMaxUses}
                      onChange={(e) => setCodeMaxUses(Number(e.target.value))}
                      aria-label={t("detail.invites.maxUsesLabel", { ns: "workspace" })}
                      className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-2 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                    />
                    <input
                      type="number"
                      min={1}
                      max={720}
                      value={codeExpiryHours}
                      onChange={(e) => setCodeExpiryHours(Number(e.target.value))}
                      aria-label={t("detail.invites.expiryHoursLabel", { ns: "workspace" })}
                      className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-2 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                    />
                  </div>
                  <div className="flex justify-end">
                    <button
                      type="submit"
                      disabled={busyAction}
                      className="rounded bg-light-primary px-4 py-2 font-label text-label-md text-light-on-primary disabled:opacity-60 dark:bg-dark-primary dark:text-dark-on-primary"
                    >
                      {t("detail.invites.generateCodeBtn", { ns: "workspace" })}
                    </button>
                  </div>
                </form>
              </div>

              {/* Active Invitations Table */}
              <div className="flex flex-col gap-2">
                <h3 className="font-label text-label-lg">
                  {t("detail.invites.activeListTitle", { ns: "workspace" })}
                </h3>
                {invites.length === 0 ? (
                  <p className="font-body text-body-sm text-light-on-surface-variant">
                    {t("detail.invites.emptyList", { ns: "workspace" })}
                  </p>
                ) : (
                  <ul className="divide-y divide-light-outline-variant dark:divide-dark-outline-variant">
                    {invites.map((inv) => (
                      <li
                        key={inv.id}
                        className="flex flex-wrap items-center justify-between gap-3 py-2.5"
                      >
                        <div className="flex flex-wrap items-center gap-2 text-body-sm">
                          <span className="rounded bg-light-surface-container-low px-2 py-0.5 font-label text-label-sm dark:bg-dark-surface-container-low">
                            {inv.invite_type === "email"
                              ? t("detail.invites.typeEmail", { ns: "workspace" })
                              : t("detail.invites.typeCode", { ns: "workspace" })}
                          </span>
                          <span className="font-mono">
                            {inv.target_email || inv.code_hint || "••••"}
                          </span>
                          <span className="rounded bg-info-container px-2 py-0.5 font-label text-label-sm text-on-info-container">
                            {inv.role}
                          </span>
                          <span className="text-light-on-surface-variant">
                            {t("detail.invites.usesLabel", {
                              ns: "workspace",
                              used: inv.use_count,
                              max: inv.max_uses,
                            })}
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          {inv.invite_type === "code" && (
                            <button
                              type="button"
                              onClick={() => void handleRotateCode(inv.id)}
                              className="inline-flex items-center gap-1 rounded border border-light-outline-variant px-2.5 py-1 font-label text-label-sm"
                            >
                              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>{t("detail.invites.rotateBtn", { ns: "workspace" })}</span>
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => void handleRevokeInvite(inv.id)}
                            className="rounded border border-error/40 px-2.5 py-1 font-label text-label-sm text-error"
                          >
                            {t("detail.invites.revokeBtn", { ns: "workspace" })}
                          </button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </section>
          )}

          {/* Member Directory */}
          <section className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="font-title text-title-md">
                {t("detail.members.title", { ns: "workspace" })}
              </h2>
              <div className="flex flex-wrap gap-2">
                <input
                  type="search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder={t("detail.members.searchPlaceholder", { ns: "workspace" })}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                />
                <select
                  aria-label={t("detail.members.allRoles", { ns: "workspace" })}
                  value={roleFilter}
                  onChange={(e) => setRoleFilter(e.target.value)}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                >
                  <option value="">{t("detail.members.allRoles", { ns: "workspace" })}</option>
                  <option value="reviewer">Reviewer</option>
                  <option value="author">Author</option>
                  <option value="member">Member</option>
                  <option value="guest">Guest</option>
                </select>
              </div>
            </div>

            {members.length === 0 ? (
              <p className="font-body text-body-md text-light-on-surface-variant">
                {t("detail.members.empty", { ns: "workspace" })}
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left font-body text-body-md">
                  <thead>
                    <tr className="border-b border-light-outline-variant font-label text-label-md text-light-on-surface-variant dark:border-dark-outline-variant">
                      <th className="py-2 pr-4">{t("detail.members.colUser", { ns: "workspace" })}</th>
                      <th className="py-2 pr-4">{t("detail.members.colRole", { ns: "workspace" })}</th>
                      <th className="py-2 pr-4">{t("detail.members.colJoined", { ns: "workspace" })}</th>
                      {(canManageMembers || canTransferOwner) && (
                        <th className="py-2 text-right">
                          {t("detail.members.colActions", { ns: "workspace" })}
                        </th>
                      )}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-light-outline-variant dark:divide-dark-outline-variant">
                    {members.map((m) => {
                      const canEditTarget = canManageMembers && (!m.is_owner || ws.my_is_owner);
                      const showTransfer =
                        canTransferOwner && m.role === "reviewer" && !m.is_owner && m.user_id !== user?.id;
                      return (
                        <tr key={m.user_id}>
                          <td className="py-3 pr-4">
                            <p className="font-label text-label-lg">
                              {m.display_name || m.email}
                            </p>
                            <p className="font-body text-body-sm text-light-on-surface-variant">
                              {m.email}
                            </p>
                          </td>
                          <td className="py-3 pr-4">
                            {canEditTarget ? (
                              <select
                                aria-label={t("detail.members.changeRoleAria", {
                                  ns: "workspace",
                                  email: m.email,
                                })}
                                value={m.role}
                                onChange={(e) =>
                                  void handleRoleChange(m.user_id, e.target.value as WorkspaceRole)
                                }
                                className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-1 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                              >
                                <option value="reviewer">Reviewer</option>
                                <option value="author">Author</option>
                                <option value="member">Member</option>
                                <option value="guest">Guest</option>
                              </select>
                            ) : (
                              <span className="inline-flex items-center gap-1 rounded-full bg-info-container px-2.5 py-0.5 font-label text-label-sm text-on-info-container">
                                {m.is_owner && <Check className="h-3 w-3" aria-hidden="true" />}
                                {m.is_owner
                                  ? t("roles.owner", { ns: "workspace" })
                                  : t(`roles.${m.role}`, { ns: "workspace" })}
                              </span>
                            )}
                          </td>
                          <td className="py-3 pr-4 font-body text-body-sm text-light-on-surface-variant">
                            {formatDateTime(m.joined_at)}
                          </td>
                          {(canManageMembers || canTransferOwner) && (
                            <td className="py-3 text-right">
                              <div className="inline-flex flex-wrap justify-end gap-2">
                                {showTransfer && (
                                  <button
                                    type="button"
                                    onClick={() => void handleTransferOwnership(m.user_id)}
                                    className="rounded border border-light-primary/50 px-2.5 py-1 font-label text-label-sm text-light-primary"
                                  >
                                    {t("detail.members.transferBtn", { ns: "workspace" })}
                                  </button>
                                )}
                                {canEditTarget && (
                                  <button
                                    type="button"
                                    onClick={() => void handleRemoveMember(m.user_id)}
                                    className="inline-flex items-center gap-1 rounded border border-error/40 px-2.5 py-1 font-label text-label-sm text-error"
                                  >
                                    <UserMinus className="h-3.5 w-3.5" aria-hidden="true" />
                                    <span>{t("detail.members.removeBtn", { ns: "workspace" })}</span>
                                  </button>
                                )}
                              </div>
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}

      {/* SETTINGS TAB (Reviewer / Owner only) */}
      {tab === "settings" && canUpdateWorkspace && (
        <div className="flex flex-col gap-gutter-lg">
          <form
            onSubmit={(e) => void handleSaveSettings(e)}
            className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface"
          >
            <h2 className="font-title text-title-md">
              {t("detail.settings.title", { ns: "workspace" })}
            </h2>
            <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
              <label className="flex flex-col gap-1">
                <span className="font-label text-label-md">
                  {t("createModal.nameLabel", { ns: "workspace" })}
                </span>
                <input
                  type="text"
                  required
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                />
              </label>

              <label className="flex flex-col gap-1">
                <span className="font-label text-label-md">
                  {t("createModal.typeLabel", { ns: "workspace" })}
                </span>
                <select
                  value={editType}
                  onChange={(e) => setEditType(e.target.value as WorkspaceType)}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                >
                  <option value="class">{t("types.class", { ns: "workspace" })}</option>
                  <option value="department">{t("types.department", { ns: "workspace" })}</option>
                  <option value="team">{t("types.team", { ns: "workspace" })}</option>
                </select>
              </label>

              <label className="flex flex-col gap-1">
                <span className="font-label text-label-md">
                  {t("detail.settings.aiThresholdLabel", { ns: "workspace" })}
                </span>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={editAiThresh}
                  onChange={(e) => setEditAiThresh(Number(e.target.value))}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                />
              </label>

              <label className="flex flex-col gap-1">
                <span className="font-label text-label-md">
                  {t("detail.settings.similarityThresholdLabel", { ns: "workspace" })}
                </span>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={editSimThresh}
                  onChange={(e) => setEditSimThresh(Number(e.target.value))}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                />
              </label>

              <label className="flex flex-col gap-1">
                <span className="font-label text-label-md">
                  {t("detail.settings.retentionLabel", { ns: "workspace" })}
                </span>
                <input
                  type="number"
                  min={7}
                  max={90}
                  value={editRetention}
                  onChange={(e) => setEditRetention(Number(e.target.value))}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                />
              </label>

              <label className="flex flex-col gap-1">
                <span className="font-label text-label-md">
                  {t("createModal.timezoneLabel", { ns: "workspace" })}
                </span>
                <input
                  type="text"
                  value={editTimezone}
                  onChange={(e) => setEditTimezone(e.target.value)}
                  className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                />
              </label>
            </div>

            <label className="flex flex-col gap-1">
              <span className="font-label text-label-md">
                {t("createModal.descLabel", { ns: "workspace" })}
              </span>
              <textarea
                rows={3}
                value={editDesc}
                onChange={(e) => setEditDesc(e.target.value)}
                className="rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
              />
            </label>

            <label className="flex items-center gap-2.5 font-body text-body-md">
              <input
                type="checkbox"
                checked={editCrossMatch}
                onChange={(e) => setEditCrossMatch(e.target.checked)}
                className="h-4 w-4 rounded border-light-outline-variant"
              />
              <span>{t("detail.settings.crossMatchingLabel", { ns: "workspace" })}</span>
            </label>

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={busyAction}
                className="rounded bg-light-primary px-4 py-2 font-label text-label-lg text-light-on-primary disabled:opacity-60 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {t("actions.save", { ns: "common" })}
              </button>
            </div>
          </form>

          {/* Cover Upload Section */}
          <section className="flex flex-wrap items-center justify-between gap-4 rounded-md border border-light-outline-variant bg-light-surface p-6 dark:border-dark-outline-variant dark:bg-dark-surface">
            <h3 className="font-title text-title-md">
              {t("detail.settings.coverTitle", { ns: "workspace" })}
            </h3>
            <div className="flex flex-wrap gap-2">
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded border border-light-outline-variant px-3.5 py-2 font-label text-label-md hover:bg-light-surface-container-low">
                <Upload className="h-4 w-4" aria-hidden="true" />
                <span>{t("detail.settings.coverUpload", { ns: "workspace" })}</span>
                <input
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  onChange={(e) => void handleCoverUpload(e)}
                  className="sr-only"
                />
              </label>
              {ws.cover_url && (
                <button
                  type="button"
                  onClick={() => void handleDeleteCover()}
                  className="rounded border border-error/40 px-3.5 py-2 font-label text-label-md text-error"
                >
                  {t("detail.settings.coverDelete", { ns: "workspace" })}
                </button>
              )}
            </div>
          </section>

          {/* Owner-only Archive Zone */}
          {canDeleteWorkspace && (
            <section className="flex flex-col gap-3 rounded-md border border-error/30 bg-error-container/40 p-6">
              <div className="flex items-center gap-2 text-error">
                <AlertTriangle className="h-5 w-5" aria-hidden="true" />
                <h3 className="font-title text-title-md">
                  {t("detail.settings.dangerTitle", { ns: "workspace" })}
                </h3>
              </div>
              <p className="font-body text-body-md text-on-error-container">
                {t("detail.settings.dangerDesc", { ns: "workspace" })}
              </p>
              <div>
                <button
                  type="button"
                  onClick={() => setArchiveConfirmOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded bg-error px-4 py-2 font-label text-label-lg text-white"
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                  <span>{t("detail.settings.deleteBtn", { ns: "workspace" })}</span>
                </button>
              </div>
            </section>
          )}

          {archiveConfirmOpen && (
            <div
              role="dialog"
              aria-modal="true"
              className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-xs"
            >
              <div className="flex w-full max-w-md flex-col gap-4 rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xl dark:bg-dark-surface">
                <h3 className="font-title text-title-lg text-error">
                  {t("detail.settings.confirmDeleteTitle", { ns: "workspace", name: ws.name })}
                </h3>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setArchiveConfirmOpen(false)}
                    className="rounded border border-light-outline-variant px-4 py-2 font-label text-label-lg"
                  >
                    {t("actions.cancel", { ns: "common" })}
                  </button>
                  <button
                    type="button"
                    disabled={busyAction}
                    onClick={() => void handleArchiveWorkspace()}
                    className="rounded bg-error px-4 py-2 font-label text-label-lg text-white disabled:opacity-60"
                  >
                    {t("actions.confirm", { ns: "common" })}
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
