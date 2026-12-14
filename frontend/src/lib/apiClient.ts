/**
 * Same-origin /api/v1 HTTP client with Zod runtime validation, CSRF headers,
 * and single-flight 401 silent refresh via HttpOnly refresh cookie.
 */

import type { ZodType } from "zod";
import i18n, { getActiveLocale, syncLocaleFromUser } from "../i18n";
import { translateErrorCode } from "../i18n/vi";
import {
  type AcceptInviteResponse,
  AcceptInviteResponseSchema,
  type AcceptedMessageResponse,
  AcceptedMessageResponseSchema,
  type ActiveSessionsResponse,
  ActiveSessionsResponseSchema,
  type AiDisclosureLevel,
  type AnalysisResult,
  AnalysisResultSchema,
  type AuthTokenResponse,
  AuthTokenResponseSchema,
  type AvatarInitResponse,
  AvatarInitResponseSchema,
  type CalendarEventsResponse,
  CalendarEventsResponseSchema,
  type CampaignBatchRerunOut,
  CampaignBatchRerunOutSchema,
  type CampaignColor,
  type CampaignOut,
  CampaignOutSchema,
  type CampaignStatus,
  type ChatSessionDetail,
  ChatSessionDetailSchema,
  type ChatSessionOut,
  ChatSessionOutSchema,
  type CitationDecisionOut,
  CitationDecisionOutSchema,
  type ClipboardAction,
  type ClipboardResultOut,
  ClipboardResultOutSchema,
  type DocumentCompareOut,
  DocumentCompareOutSchema,
  type DocumentOut,
  DocumentOutSchema,
  type DocumentSort,
  type DocumentUploadInitResponse,
  DocumentUploadInitResponseSchema,
  type DocumentUploadSlotOut,
  DocumentUploadSlotOutSchema,
  type DocumentVersionDownloadOut,
  DocumentVersionDownloadOutSchema,
  type DocumentVersionListResponse,
  DocumentVersionListResponseSchema,
  type DocumentVersionOut,
  DocumentVersionOutSchema,
  type EmailMode,
  ErrorResponseSchema,
  type FileDownloadUrlResponse,
  FileDownloadUrlResponseSchema,
  type FileOut,
  FileOutSchema,
  type FolderListResponse,
  FolderListResponseSchema,
  type FolderOut,
  FolderOutSchema,
  type InviteType,
  type JobActionResponse,
  JobActionResponseSchema,
  type JobOut,
  JobOutSchema,
  type JobStatus,
  type LinkedOAuthAccountsResponse,
  LinkedOAuthAccountsResponseSchema,
  type LoginStatsOut,
  LoginStatsOutSchema,
  type ManualScanTriggerOut,
  ManualScanTriggerOutSchema,
  type MarkNotificationReadOut,
  MarkNotificationReadOutSchema,
  type MediaKind,
  type NotificationPrefsOut,
  NotificationPrefsOutSchema,
  type OAuthLinkStartResponse,
  OAuthLinkStartResponseSchema,
  type OAuthProviderName,
  type PaginatedAnalyses,
  PaginatedAnalysesSchema,
  type PaginatedCampaigns,
  PaginatedCampaignsSchema,
  type PaginatedDocuments,
  PaginatedDocumentsSchema,
  type PaginatedFiles,
  PaginatedFilesSchema,
  type PaginatedJobs,
  PaginatedJobsSchema,
  type PaginatedLoginActivity,
  PaginatedLoginActivitySchema,
  type PaginatedNotifications,
  PaginatedNotificationsSchema,
  type PaginatedReferencesOut,
  PaginatedReferencesOutSchema,
  type PaginatedWorkspaceMembers,
  PaginatedWorkspaceMembersSchema,
  type PresignUploadResponse,
  PresignUploadResponseSchema,
  type ProfileOut,
  ProfileOutSchema,
  type ReadAllNotificationsOut,
  ReadAllNotificationsOutSchema,
  type ReferenceDocumentOut,
  ReferenceDocumentOutSchema,
  type ReferenceUploadInitOut,
  ReferenceUploadInitOutSchema,
  type RegisterResponse,
  RegisterResponseSchema,
  type RerunAnalysisOut,
  RerunAnalysisOutSchema,
  type RevisionSuggestionListOut,
  RevisionSuggestionListOutSchema,
  type SimilarityRerunOut,
  SimilarityRerunOutSchema,
  type SimilarityResultOut,
  SimilarityResultOutSchema,
  type SimilaritySourcePreviewOut,
  SimilaritySourcePreviewOutSchema,
  type SubmissionStatus,
  type TagListResponse,
  TagListResponseSchema,
  type TagOut,
  TagOutSchema,
  type TrashListResponse,
  TrashListResponseSchema,
  type UserPublic,
  UserPublicSchema,
  type VersionAnalysisHistoryOut,
  VersionAnalysisHistoryOutSchema,
  type WorkspaceCoverInitResponse,
  WorkspaceCoverInitResponseSchema,
  type WorkspaceInviteListResponse,
  WorkspaceInviteListResponseSchema,
  type WorkspaceInviteOut,
  WorkspaceInviteOutSchema,
  type WorkspaceListResponse,
  WorkspaceListResponseSchema,
  type WorkspaceMemberOut,
  WorkspaceMemberOutSchema,
  type WorkspaceRole,
  type WorkspaceSummary,
  WorkspaceSummarySchema,
  type WorkspaceType,
} from "../schemas/api";
import {
  clearAuthSession,
  getAccessToken,
  getCsrfToken,
  markAuthInitialized,
  readCsrfCookie,
  setAuthSession,
  updateAuthUser,
} from "./authStore";

const API_BASE = "/api/v1";

export interface FieldError {
  field: string | null;
  message: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: FieldError[];
  readonly retryAfter: number | null;
  readonly etag: string | null;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    details?: FieldError[];
    retryAfter?: number | null;
    etag?: string | null;
  }) {
    super(params.message);
    this.name = "ApiError";
    this.status = params.status;
    this.code = params.code;
    this.details = params.details ?? [];
    this.retryAfter = params.retryAfter ?? null;
    this.etag = params.etag ?? null;
  }
}

let inflightRefresh: Promise<boolean> | null = null;

async function parseErrorResponse(response: Response): Promise<ApiError> {
  const retryRaw = response.headers.get("retry-after");
  const retryAfter = retryRaw ? Number.parseInt(retryRaw, 10) : null;
  const safeRetry = retryAfter !== null && Number.isFinite(retryAfter) ? retryAfter : null;
  const etag = response.headers.get("etag");

  try {
    const raw: unknown = await response.json();
    const parsed = ErrorResponseSchema.safeParse(raw);
    if (parsed.success) {
      const { code, message, details } = parsed.data.error;
      return new ApiError({
        status: response.status,
        code,
        message: message || translateErrorCode(code),
        details: (details ?? []).map((d) => ({ field: d.field ?? null, message: d.message })),
        retryAfter: safeRetry,
        etag,
      });
    }
  } catch {
    // Fall through to generic status mapping.
  }

  const fallbackCode =
    response.status === 401
      ? "AUTH_TOKEN_INVALID"
      : response.status === 404
        ? "RESOURCE_NOT_FOUND"
        : response.status === 428
          ? "PRECONDITION_REQUIRED"
          : response.status === 429
            ? "RATE_LIMITED"
            : "INTERNAL_ERROR";

  return new ApiError({
    status: response.status,
    code: fallbackCode,
    message: translateErrorCode(fallbackCode),
    retryAfter: safeRetry,
    etag,
  });
}

/**
 * Silently rotate the HttpOnly refresh cookie into a fresh in-memory access token.
 * Deduplicated so concurrent 401 responses only trigger a single refresh request.
 */
export async function silentRefresh(): Promise<boolean> {
  if (inflightRefresh) {
    return inflightRefresh;
  }

  inflightRefresh = (async () => {
    const csrf = getCsrfToken();
    if (!csrf) {
      clearAuthSession();
      return false;
    }

    try {
      const response = await fetch(`${API_BASE}/auth/refresh`, {
        method: "POST",
        credentials: "include",
        headers: {
          "X-CSRF-Token": csrf,
          "Accept-Language": getActiveLocale(),
        },
      });
      if (!response.ok) {
        clearAuthSession();
        return false;
      }
      const data: unknown = await response.json();
      const parsed = AuthTokenResponseSchema.safeParse(data);
      if (!parsed.success) {
        clearAuthSession();
        return false;
      }
      setAuthSession(parsed.data);
      void syncLocaleFromUser(parsed.data.user.locale);
      return true;
    } catch {
      clearAuthSession();
      return false;
    } finally {
      inflightRefresh = null;
    }
  })();

  return inflightRefresh;
}

/** Attempt silent session restoration on app boot only if CSRF cookie exists. */
export async function bootstrapAuthSession(): Promise<boolean> {
  if (getAccessToken()) {
    markAuthInitialized();
    return true;
  }
  if (!readCsrfCookie()) {
    markAuthInitialized();
    return false;
  }
  return silentRefresh();
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  headers?: Record<string, string>;
  auth?: boolean;
  csrf?: boolean;
  allowRefreshRetry?: boolean;
  signal?: AbortSignal;
}

async function rawApiFetch(path: string, options: RequestOptions): Promise<Response> {
  const headers: Record<string, string> = {
    "Accept-Language": getActiveLocale(),
    ...(options.headers ?? {}),
  };
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (options.auth !== false) {
    const token = getAccessToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
  }
  if (options.csrf) {
    const csrf = getCsrfToken();
    if (csrf) {
      headers["X-CSRF-Token"] = csrf;
    }
  }

  return fetch(`${API_BASE}${path}`, {
    method: options.method ?? "GET",
    credentials: "include",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    signal: options.signal,
  });
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions,
  schema: ZodType<T, unknown> | null,
): Promise<T> {
  let response = await rawApiFetch(path, options);

  const shouldRetryAuth =
    response.status === 401 && options.auth !== false && options.allowRefreshRetry !== false;

  if (shouldRetryAuth) {
    const refreshed = await silentRefresh();
    if (refreshed) {
      response = await rawApiFetch(path, { ...options, allowRefreshRetry: false });
    }
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  if (schema === null || response.status === 204) {
    return undefined as T;
  }

  const raw: unknown = await response.json();
  const parsed = schema.safeParse(raw);
  if (!parsed.success) {
    throw new ApiError({
      status: response.status,
      code: "INVALID_RESPONSE",
      message: i18n.t("invalidResponse", { ns: "errors" }),
    });
  }
  return parsed.data;
}

// --- Auth & Account ---

export async function registerUser(
  email: string,
  password: string,
  options?: { display_name?: string; locale?: "vi" | "en" },
): Promise<RegisterResponse> {
  const body: {
    email: string;
    password: string;
    display_name?: string;
    locale?: "vi" | "en";
  } = { email, password };
  if (options?.display_name) {
    body.display_name = options.display_name;
  }
  if (options?.locale) {
    body.locale = options.locale;
  }
  return apiRequest(
    "/auth/register",
    { method: "POST", body, auth: false, allowRefreshRetry: false },
    RegisterResponseSchema,
  );
}

export async function forgotPassword(email: string): Promise<AcceptedMessageResponse> {
  return apiRequest(
    "/auth/forgot-password",
    { method: "POST", body: { email }, auth: false, allowRefreshRetry: false },
    AcceptedMessageResponseSchema,
  );
}

export async function resetPassword(
  token: string,
  new_password: string,
): Promise<AcceptedMessageResponse> {
  return apiRequest(
    "/auth/reset-password",
    { method: "POST", body: { token, new_password }, auth: false, allowRefreshRetry: false },
    AcceptedMessageResponseSchema,
  );
}

export async function requestEmailVerification(): Promise<AcceptedMessageResponse> {
  return apiRequest(
    "/auth/verify-email/request",
    { method: "POST" },
    AcceptedMessageResponseSchema,
  );
}

export async function confirmEmailVerification(token: string): Promise<AcceptedMessageResponse> {
  return apiRequest(
    "/auth/verify-email/confirm",
    { method: "POST", body: { token }, auth: false, allowRefreshRetry: false },
    AcceptedMessageResponseSchema,
  );
}

export async function loginUser(
  email: string,
  password: string,
  rememberDevice = true,
): Promise<AuthTokenResponse> {
  const result = await apiRequest(
    "/auth/login",
    {
      method: "POST",
      body: { email, password, remember_device: rememberDevice },
      auth: false,
      allowRefreshRetry: false,
    },
    AuthTokenResponseSchema,
  );
  setAuthSession(result);
  void syncLocaleFromUser(result.user.locale);
  return result;
}

export async function logoutUser(): Promise<void> {
  try {
    await apiRequest(
      "/auth/logout",
      { method: "POST", auth: false, csrf: true, allowRefreshRetry: false },
      null,
    );
  } finally {
    clearAuthSession();
  }
}

export async function logoutAllSessions(): Promise<void> {
  try {
    await apiRequest("/auth/logout-all", { method: "POST" }, null);
  } finally {
    clearAuthSession();
  }
}

export async function fetchCurrentUser(): Promise<UserPublic> {
  const user = await apiRequest("/auth/me", { method: "GET" }, UserPublicSchema);
  updateAuthUser(user);
  void syncLocaleFromUser(user.locale);
  return user;
}

export async function getMyProfile(): Promise<ProfileOut> {
  const profile = await apiRequest("/me/profile", { method: "GET" }, ProfileOutSchema);
  updateAuthUser(profile);
  return profile;
}

export async function updateProfilePreferences(params: {
  display_name?: string;
  bio?: string;
  locale?: "vi" | "en";
  timezone?: string;
  week_start?: "auto" | "monday" | "sunday";
}): Promise<ProfileOut> {
  const updated = await apiRequest(
    "/me/profile",
    { method: "PATCH", body: params },
    ProfileOutSchema,
  );
  updateAuthUser(updated);
  return updated;
}

export async function changeMyPassword(
  current_password: string | null,
  new_password: string,
): Promise<AcceptedMessageResponse> {
  const body =
    current_password !== null
      ? { current_password, new_password }
      : { new_password };
  return apiRequest(
    "/me/password",
    { method: "POST", body },
    AcceptedMessageResponseSchema,
  );
}

export async function initAvatarUpload(params: {
  content_type: "image/jpeg" | "image/png" | "image/webp";
  size_bytes: number;
}): Promise<AvatarInitResponse> {
  return apiRequest(
    "/me/avatar/init",
    { method: "POST", body: params },
    AvatarInitResponseSchema,
  );
}

export async function completeAvatarUpload(
  object_key: string,
): Promise<AcceptedMessageResponse> {
  return apiRequest(
    "/me/avatar/complete",
    { method: "POST", body: { object_key } },
    AcceptedMessageResponseSchema,
  );
}

export async function deleteMyAvatar(): Promise<void> {
  return apiRequest("/me/avatar", { method: "DELETE" }, null);
}

export async function getMyLoginActivity(params?: {
  method?: string;
  outcome?: string;
  limit?: number;
  offset?: number;
}): Promise<PaginatedLoginActivity> {
  const search = new URLSearchParams();
  if (params?.method) search.set("method", params.method);
  if (params?.outcome) search.set("outcome", params.outcome);
  if (params?.limit !== undefined) search.set("limit", String(params.limit));
  if (params?.offset !== undefined) search.set("offset", String(params.offset));
  const qs = search.toString();
  return apiRequest(
    `/me/security/login-activity${qs ? `?${qs}` : ""}`,
    { method: "GET" },
    PaginatedLoginActivitySchema,
  );
}

export async function getMyLoginStats(days = 30): Promise<LoginStatsOut> {
  return apiRequest(
    `/me/security/stats?days=${encodeURIComponent(String(days))}`,
    { method: "GET" },
    LoginStatsOutSchema,
  );
}

export async function getMySessions(): Promise<ActiveSessionsResponse> {
  return apiRequest("/me/sessions", { method: "GET" }, ActiveSessionsResponseSchema);
}

export async function revokeMySession(familyId: string): Promise<void> {
  return apiRequest(
    `/me/sessions/${encodeURIComponent(familyId)}`,
    { method: "DELETE" },
    null,
  );
}

export function buildOAuthStartUrl(
  provider: OAuthProviderName,
  options?: { next?: string; locale?: string },
): string {
  const qs = new URLSearchParams();
  if (options?.next) qs.set("next", options.next);
  if (options?.locale) qs.set("locale", options.locale);
  const query = qs.toString();
  return `${API_BASE}/auth/oauth/${encodeURIComponent(provider)}/start${query ? `?${query}` : ""}`;
}

export function redirectToExternalUrl(url: string): void {
  window.location.assign(url);
}

export async function getLinkedOAuthAccounts(): Promise<LinkedOAuthAccountsResponse> {
  return apiRequest(
    "/me/oauth",
    { method: "GET" },
    LinkedOAuthAccountsResponseSchema,
  );
}

export async function startOAuthLink(
  provider: OAuthProviderName,
  nextPath = "/settings?tab=linked",
): Promise<OAuthLinkStartResponse> {
  return apiRequest(
    `/me/oauth/${encodeURIComponent(provider)}/link-start`,
    { method: "POST", body: { next_path: nextPath } },
    OAuthLinkStartResponseSchema,
  );
}

export async function unlinkOAuthAccount(provider: OAuthProviderName): Promise<void> {
  return apiRequest(
    `/me/oauth/${encodeURIComponent(provider)}`,
    { method: "DELETE" },
    null,
  );
}

export async function deleteAccount(
  confirmation: string | { password?: string; confirm_email?: string },
): Promise<void> {
  const body =
    typeof confirmation === "string"
      ? { password: confirmation }
      : confirmation;
  await apiRequest("/account", { method: "DELETE", body }, null);
  clearAuthSession();
}

// --- Files ---

export async function presignUpload(params: {
  filename: string;
  content_type: string;
  size_bytes: number;
  ai_disclosure_level?: AiDisclosureLevel;
  ai_disclosure_tools?: string;
  ai_disclosure_note?: string;
}): Promise<PresignUploadResponse> {
  return apiRequest(
    "/files/presign-upload",
    { method: "POST", body: params },
    PresignUploadResponseSchema,
  );
}

export async function updateFileDisclosure(
  fileId: string,
  payload: {
    ai_disclosure_level: AiDisclosureLevel;
    ai_disclosure_tools?: string | null;
    ai_disclosure_note?: string | null;
  },
): Promise<FileOut> {
  return apiRequest(
    `/files/${encodeURIComponent(fileId)}/disclosure`,
    { method: "PATCH", body: payload },
    FileOutSchema,
  );
}

export async function completeUpload(fileId: string): Promise<FileOut> {
  return apiRequest(`/files/${encodeURIComponent(fileId)}/complete`, { method: "POST" }, FileOutSchema);
}

export async function getFile(fileId: string, signal?: AbortSignal): Promise<FileOut> {
  return apiRequest(`/files/${encodeURIComponent(fileId)}`, { method: "GET", signal }, FileOutSchema);
}

export async function listFiles(params?: {
  limit?: number;
  offset?: number;
}): Promise<PaginatedFiles> {
  const search = new URLSearchParams();
  if (params?.limit !== undefined) search.set("limit", String(params.limit));
  if (params?.offset !== undefined) search.set("offset", String(params.offset));
  const qs = search.toString();
  return apiRequest(`/files${qs ? `?${qs}` : ""}`, { method: "GET" }, PaginatedFilesSchema);
}

export async function getFileDownloadUrl(fileId: string): Promise<FileDownloadUrlResponse> {
  return apiRequest(
    `/files/${encodeURIComponent(fileId)}/download-url`,
    { method: "GET" },
    FileDownloadUrlResponseSchema,
  );
}

export async function deleteFile(fileId: string): Promise<void> {
  return apiRequest(`/files/${encodeURIComponent(fileId)}`, { method: "DELETE" }, null);
}

// --- Analyses ---

export async function createAnalysis(
  fileId: string,
  outputLanguage?: "vi" | "en",
): Promise<AnalysisResult> {
  const body = outputLanguage ? { file_id: fileId, output_language: outputLanguage } : { file_id: fileId };
  return apiRequest(
    "/analyses",
    { method: "POST", body },
    AnalysisResultSchema,
  );
}

export async function listAnalyses(params: {
  status?: string;
  file_category?: string;
  sort_by?: "created_at" | "ai_probability";
  sort_order?: "asc" | "desc";
  limit?: number;
  offset?: number;
}): Promise<PaginatedAnalyses> {
  const search = new URLSearchParams();
  if (params.status) search.set("status", params.status);
  if (params.file_category) search.set("file_category", params.file_category);
  if (params.sort_by) search.set("sort_by", params.sort_by);
  if (params.sort_order) search.set("sort_order", params.sort_order);
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  if (params.offset !== undefined) search.set("offset", String(params.offset));
  const qs = search.toString();
  return apiRequest(`/analyses${qs ? `?${qs}` : ""}`, { method: "GET" }, PaginatedAnalysesSchema);
}

export async function getAnalysis(analysisId: string): Promise<AnalysisResult> {
  return apiRequest(
    `/analyses/${encodeURIComponent(analysisId)}`,
    { method: "GET" },
    AnalysisResultSchema,
  );
}

export async function deleteAnalysis(analysisId: string): Promise<void> {
  return apiRequest(`/analyses/${encodeURIComponent(analysisId)}`, { method: "DELETE" }, null);
}

export async function listVersionAnalyses(
  docId: string,
  versionId: string,
): Promise<VersionAnalysisHistoryOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(docId)}/versions/${encodeURIComponent(versionId)}/analyses`,
    { method: "GET" },
    VersionAnalysisHistoryOutSchema,
  );
}

export async function rerunVersionAnalysis(
  docId: string,
  versionId: string,
  outputLanguage?: "vi" | "en",
): Promise<RerunAnalysisOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(docId)}/versions/${encodeURIComponent(versionId)}/analyses/rerun`,
    {
      method: "POST",
      body: outputLanguage ? { output_language: outputLanguage } : {},
    },
    RerunAnalysisOutSchema,
  );
}

export async function rerunAnalysisById(
  analysisId: string,
  outputLanguage?: "vi" | "en",
): Promise<RerunAnalysisOut> {
  return apiRequest(
    `/analyses/${encodeURIComponent(analysisId)}/rerun`,
    {
      method: "POST",
      body: outputLanguage ? { output_language: outputLanguage } : {},
    },
    RerunAnalysisOutSchema,
  );
}

export async function rerunCampaignAnalyses(
  wsId: string,
  campaignId: string,
  outputLanguage?: "vi" | "en",
): Promise<CampaignBatchRerunOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/campaigns/${encodeURIComponent(campaignId)}/analyses/rerun`,
    {
      method: "POST",
      body: outputLanguage ? { output_language: outputLanguage } : {},
    },
    CampaignBatchRerunOutSchema,
  );
}

export async function getRevisionSuggestions(
  analysisId: string,
): Promise<RevisionSuggestionListOut> {
  return apiRequest(
    `/analyses/${encodeURIComponent(analysisId)}/revision-suggestions`,
    { method: "GET" },
    RevisionSuggestionListOutSchema,
  );
}

export async function compareDocumentVersions(
  docId: string,
  v1Id: string,
  v2Id: string,
): Promise<DocumentCompareOut> {
  const qs = new URLSearchParams({ v1: v1Id, v2: v2Id });
  return apiRequest(
    `/documents/${encodeURIComponent(docId)}/compare?${qs.toString()}`,
    { method: "GET" },
    DocumentCompareOutSchema,
  );
}

// --- Chat ---

export async function createChatSession(
  analysisId: string,
  title?: string,
): Promise<ChatSessionOut> {
  const body = title ? { analysis_id: analysisId, title } : { analysis_id: analysisId };
  return apiRequest("/chat/sessions", { method: "POST", body }, ChatSessionOutSchema);
}

export async function getChatSession(sessionId: string): Promise<ChatSessionDetail> {
  return apiRequest(
    `/chat/sessions/${encodeURIComponent(sessionId)}`,
    { method: "GET" },
    ChatSessionDetailSchema,
  );
}

export async function deleteChatSession(sessionId: string): Promise<void> {
  return apiRequest(`/chat/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" }, null);
}

// --- Workspaces, Members & Invites (Phase 5) ---

export async function listWorkspaces(): Promise<WorkspaceListResponse> {
  return apiRequest("/workspaces", { method: "GET" }, WorkspaceListResponseSchema);
}

export async function createWorkspace(params: {
  name: string;
  slug?: string;
  workspace_type?: WorkspaceType;
  description?: string;
  timezone?: string;
}): Promise<WorkspaceSummary> {
  return apiRequest("/workspaces", { method: "POST", body: params }, WorkspaceSummarySchema);
}

export async function getWorkspace(wsId: string): Promise<WorkspaceSummary> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}`,
    { method: "GET" },
    WorkspaceSummarySchema,
  );
}

export async function updateWorkspace(
  wsId: string,
  params: {
    name?: string;
    workspace_type?: WorkspaceType;
    description?: string | null;
    timezone?: string;
    allow_cross_workspace_matching?: boolean;
    default_ai_flag_threshold?: number;
    default_similarity_flag_threshold?: number;
    retention_days?: number;
  },
): Promise<WorkspaceSummary> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}`,
    { method: "PATCH", body: params },
    WorkspaceSummarySchema,
  );
}

export async function archiveWorkspace(wsId: string): Promise<void> {
  return apiRequest(`/workspaces/${encodeURIComponent(wsId)}`, { method: "DELETE" }, null);
}

export async function initWorkspaceCoverUpload(
  wsId: string,
  params: { content_type: "image/jpeg" | "image/png" | "image/webp"; size_bytes: number },
): Promise<WorkspaceCoverInitResponse> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/cover/init`,
    { method: "POST", body: params },
    WorkspaceCoverInitResponseSchema,
  );
}

export async function completeWorkspaceCoverUpload(
  wsId: string,
  object_key: string,
): Promise<AcceptedMessageResponse> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/cover/complete`,
    { method: "POST", body: { object_key } },
    AcceptedMessageResponseSchema,
  );
}

export async function deleteWorkspaceCover(wsId: string): Promise<void> {
  return apiRequest(`/workspaces/${encodeURIComponent(wsId)}/cover`, { method: "DELETE" }, null);
}

export async function listWorkspaceMembers(
  wsId: string,
  params?: { role?: WorkspaceRole; q?: string; limit?: number; offset?: number },
): Promise<PaginatedWorkspaceMembers> {
  const qs = new URLSearchParams();
  if (params?.role) qs.set("role", params.role);
  if (params?.q) qs.set("q", params.q);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/members${suffix}`,
    { method: "GET" },
    PaginatedWorkspaceMembersSchema,
  );
}

export async function updateWorkspaceMemberRole(
  wsId: string,
  uid: string,
  role: WorkspaceRole,
): Promise<WorkspaceMemberOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/members/${encodeURIComponent(uid)}`,
    { method: "PATCH", body: { role } },
    WorkspaceMemberOutSchema,
  );
}

export async function removeWorkspaceMember(wsId: string, uid: string): Promise<void> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/members/${encodeURIComponent(uid)}`,
    { method: "DELETE" },
    null,
  );
}

export async function leaveWorkspace(wsId: string): Promise<void> {
  return apiRequest(`/workspaces/${encodeURIComponent(wsId)}/leave`, { method: "POST" }, null);
}

export async function transferWorkspaceOwnership(
  wsId: string,
  target_user_id: string,
): Promise<WorkspaceMemberOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/transfer-ownership`,
    { method: "POST", body: { target_user_id } },
    WorkspaceMemberOutSchema,
  );
}

export async function listWorkspaceInvites(
  wsId: string,
  includeInactive = false,
): Promise<WorkspaceInviteListResponse> {
  const qs = includeInactive ? "?include_inactive=true" : "";
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/invites${qs}`,
    { method: "GET" },
    WorkspaceInviteListResponseSchema,
  );
}

export async function createWorkspaceInvite(
  wsId: string,
  params: {
    invite_type: InviteType;
    target_email?: string;
    role: WorkspaceRole;
    max_uses?: number;
    expires_in_hours?: number;
    revoke_existing_codes?: boolean;
  },
): Promise<WorkspaceInviteOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/invites`,
    { method: "POST", body: params },
    WorkspaceInviteOutSchema,
  );
}

export async function rotateWorkspaceInviteCode(
  wsId: string,
  inviteId: string,
): Promise<WorkspaceInviteOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/invites/${encodeURIComponent(inviteId)}/rotate`,
    { method: "POST" },
    WorkspaceInviteOutSchema,
  );
}

export async function revokeWorkspaceInvite(wsId: string, inviteId: string): Promise<void> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/invites/${encodeURIComponent(inviteId)}`,
    { method: "DELETE" },
    null,
  );
}

export async function acceptWorkspaceInvite(params: {
  token?: string;
  code?: string;
}): Promise<AcceptInviteResponse> {
  return apiRequest("/invites/accept", { method: "POST", body: params }, AcceptInviteResponseSchema);
}

// --- Phase 6: Campaigns & Calendar ---

export interface CampaignCreatePayload {
  title: string;
  description?: string | null;
  status: "draft" | "open";
  start_at: string;
  deadline: string;
  end_at?: string | null;
  allow_late_submission: boolean;
  allowed_mime_types: string[];
  max_file_size_mb: number;
  max_files_per_submission: number;
  allow_resubmission: boolean;
  max_resubmissions: number;
  auto_scan: boolean;
  require_ai_disclosure?: boolean;
  blind_grading?: boolean;
  ai_flag_threshold: number;
  similarity_flag_threshold: number;
  similarity_exclude_quotes?: boolean;
  similarity_exclude_references?: boolean;
  similarity_author_visible?: boolean;
  appeal_window_days: 0 | 7 | 14;
  color: CampaignColor;
}

export interface CampaignUpdatePayload {
  title?: string;
  description?: string | null;
  status?: CampaignStatus;
  start_at?: string;
  deadline?: string;
  end_at?: string;
  allow_late_submission?: boolean;
  allowed_mime_types?: string[];
  max_file_size_mb?: number;
  max_files_per_submission?: number;
  allow_resubmission?: boolean;
  max_resubmissions?: number;
  auto_scan?: boolean;
  require_ai_disclosure?: boolean;
  blind_grading?: boolean;
  ai_flag_threshold?: number;
  similarity_flag_threshold?: number;
  similarity_exclude_quotes?: boolean;
  similarity_exclude_references?: boolean;
  similarity_author_visible?: boolean;
  appeal_window_days?: 0 | 7 | 14;
  color?: CampaignColor;
}

export async function listWorkspaceCampaigns(
  wsId: string,
  params?: { status?: CampaignStatus; limit?: number; offset?: number },
): Promise<PaginatedCampaigns> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/campaigns${suffix}`,
    { method: "GET" },
    PaginatedCampaignsSchema,
  );
}

export async function createWorkspaceCampaign(
  wsId: string,
  payload: CampaignCreatePayload,
): Promise<CampaignOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/campaigns`,
    { method: "POST", body: payload },
    CampaignOutSchema,
  );
}

export async function getWorkspaceCampaign(wsId: string, cid: string): Promise<CampaignOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/campaigns/${encodeURIComponent(cid)}`,
    { method: "GET" },
    CampaignOutSchema,
  );
}

export async function updateWorkspaceCampaign(
  wsId: string,
  cid: string,
  payload: CampaignUpdatePayload,
): Promise<CampaignOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/campaigns/${encodeURIComponent(cid)}`,
    { method: "PATCH", body: payload },
    CampaignOutSchema,
  );
}

export async function patchCampaignSchedule(
  cid: string,
  ifMatch: string,
  payload: { start_at: string; deadline: string; end_at: string },
): Promise<CampaignOut> {
  return apiRequest(
    `/campaigns/${encodeURIComponent(cid)}/schedule`,
    { method: "PATCH", body: payload, headers: { "If-Match": ifMatch } },
    CampaignOutSchema,
  );
}

export async function listCalendarEvents(params: {
  start?: string;
  end?: string;
  workspace_id?: string;
  timezone?: string;
}): Promise<CalendarEventsResponse> {
  const qs = new URLSearchParams();
  if (params.start) qs.set("start", params.start);
  if (params.end) qs.set("end", params.end);
  if (params.workspace_id) qs.set("workspace_id", params.workspace_id);
  if (params.timezone) qs.set("timezone", params.timezone);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest(`/calendar/events${suffix}`, { method: "GET" }, CalendarEventsResponseSchema);
}

export async function downloadCalendarIcs(params: {
  start?: string;
  end?: string;
  workspace_id?: string;
  timezone?: string;
}): Promise<Blob> {
  const qs = new URLSearchParams();
  if (params.start) qs.set("start", params.start);
  if (params.end) qs.set("end", params.end);
  if (params.workspace_id) qs.set("workspace_id", params.workspace_id);
  if (params.timezone) qs.set("timezone", params.timezone);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  let response = await rawApiFetch(`/calendar/export.ics${suffix}`, { method: "GET" });
  if (response.status === 401) {
    const refreshed = await silentRefresh();
    if (refreshed) {
      response = await rawApiFetch(`/calendar/export.ics${suffix}`, {
        method: "GET",
        allowRefreshRetry: false,
      });
    }
  }
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.blob();
}

/* --- Phase 7: Folders, Tags, Documents, Versions, Clipboard & Trash --- */

export async function listWorkspaceFolders(wsId: string): Promise<FolderListResponse> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/folders`,
    { method: "GET" },
    FolderListResponseSchema,
  );
}

export async function createWorkspaceFolder(
  wsId: string,
  payload: { name: string; parent_id?: string | null },
): Promise<FolderOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/folders`,
    { method: "POST", body: payload },
    FolderOutSchema,
  );
}

export async function updateWorkspaceFolder(
  wsId: string,
  folderId: string,
  payload: { name?: string; parent_id?: string | null },
): Promise<FolderOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/folders/${encodeURIComponent(folderId)}`,
    { method: "PATCH", body: payload },
    FolderOutSchema,
  );
}

export async function deleteWorkspaceFolder(wsId: string, folderId: string): Promise<void> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/folders/${encodeURIComponent(folderId)}`,
    { method: "DELETE" },
    null,
  );
}

export async function listWorkspaceTags(wsId: string): Promise<TagListResponse> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/tags`,
    { method: "GET" },
    TagListResponseSchema,
  );
}

export async function createWorkspaceTag(
  wsId: string,
  payload: { name: string; color?: CampaignColor },
): Promise<TagOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/tags`,
    { method: "POST", body: payload },
    TagOutSchema,
  );
}

export async function deleteWorkspaceTag(wsId: string, tagId: string): Promise<void> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/tags/${encodeURIComponent(tagId)}`,
    { method: "DELETE" },
    null,
  );
}

export interface DocumentUploadFilePayload {
  title?: string | null;
  filename: string;
  content_type: string;
  size_bytes: number;
}

export async function initDocumentsBatchUpload(
  wsId: string,
  payload: {
    campaign_id?: string | null;
    folder_id?: string | null;
    files: DocumentUploadFilePayload[];
    ai_disclosure_level?: AiDisclosureLevel;
    ai_disclosure_tools?: string;
    ai_disclosure_note?: string;
  },
): Promise<DocumentUploadInitResponse> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents/upload-init`,
    { method: "POST", body: payload },
    DocumentUploadInitResponseSchema,
  );
}

export async function initDocumentNewVersion(
  wsId: string,
  docId: string,
  payload: {
    filename: string;
    content_type: string;
    size_bytes: number;
    ai_disclosure_level?: AiDisclosureLevel;
    ai_disclosure_tools?: string;
    ai_disclosure_note?: string;
  },
): Promise<DocumentUploadSlotOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents/${encodeURIComponent(docId)}/versions`,
    { method: "POST", body: payload },
    DocumentUploadSlotOutSchema,
  );
}

export async function updateDocumentVersionDisclosure(
  wsId: string,
  docId: string,
  versionId: string,
  payload: {
    ai_disclosure_level: AiDisclosureLevel;
    ai_disclosure_tools?: string | null;
    ai_disclosure_note?: string | null;
  },
): Promise<DocumentVersionOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents/${encodeURIComponent(docId)}/versions/${encodeURIComponent(versionId)}/disclosure`,
    { method: "PATCH", body: payload },
    DocumentVersionOutSchema,
  );
}

export async function completeDocumentVersionUpload(
  wsId: string,
  docId: string,
  versionId: string,
): Promise<DocumentVersionOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents/${encodeURIComponent(docId)}/versions/complete`,
    { method: "POST", body: { version_id: versionId } },
    DocumentVersionOutSchema,
  );
}

export interface DocumentQueryParams {
  q?: string;
  campaign_id?: string;
  folder_id?: string;
  tag_ids?: string[];
  status?: SubmissionStatus;
  media_kind?: MediaKind;
  is_late?: boolean;
  owner_id?: string;
  has_duplicate?: boolean;
  date_from?: string;
  date_to?: string;
  sort?: DocumentSort;
  limit?: number;
  offset?: number;
}

export async function listWorkspaceDocuments(
  wsId: string,
  params?: DocumentQueryParams,
): Promise<PaginatedDocuments> {
  const qs = new URLSearchParams();
  if (params?.q) qs.set("q", params.q);
  if (params?.campaign_id) qs.set("campaign_id", params.campaign_id);
  if (params?.folder_id) qs.set("folder_id", params.folder_id);
  if (params?.tag_ids && params.tag_ids.length > 0) {
    for (const tid of params.tag_ids) {
      qs.append("tag_ids", tid);
    }
  }
  if (params?.status) qs.set("status", params.status);
  if (params?.media_kind) qs.set("media_kind", params.media_kind);
  if (params?.is_late !== undefined) qs.set("is_late", String(params.is_late));
  if (params?.owner_id) qs.set("owner_id", params.owner_id);
  if (params?.has_duplicate !== undefined) qs.set("has_duplicate", String(params.has_duplicate));
  if (params?.date_from) qs.set("date_from", params.date_from);
  if (params?.date_to) qs.set("date_to", params.date_to);
  if (params?.sort) qs.set("sort", params.sort);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents${suffix}`,
    { method: "GET" },
    PaginatedDocumentsSchema,
  );
}

export async function getWorkspaceDocument(wsId: string, docId: string): Promise<DocumentOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents/${encodeURIComponent(docId)}`,
    { method: "GET" },
    DocumentOutSchema,
  );
}

export async function updateWorkspaceDocument(
  wsId: string,
  docId: string,
  payload: { title?: string; folder_id?: string | null; tag_ids?: string[] },
): Promise<DocumentOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents/${encodeURIComponent(docId)}`,
    { method: "PATCH", body: payload },
    DocumentOutSchema,
  );
}

export async function trashWorkspaceDocument(wsId: string, docId: string): Promise<DocumentOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents/${encodeURIComponent(docId)}`,
    { method: "DELETE" },
    DocumentOutSchema,
  );
}

export async function listDocumentVersions(
  wsId: string,
  docId: string,
): Promise<DocumentVersionListResponse> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents/${encodeURIComponent(docId)}/versions`,
    { method: "GET" },
    DocumentVersionListResponseSchema,
  );
}

export async function getDocumentVersionDownloadUrl(
  wsId: string,
  docId: string,
  versionId: string,
): Promise<DocumentVersionDownloadOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents/${encodeURIComponent(docId)}/versions/${encodeURIComponent(versionId)}/download`,
    { method: "GET" },
    DocumentVersionDownloadOutSchema,
  );
}

export async function executeDocumentsClipboard(
  wsId: string,
  payload: { action: ClipboardAction; document_ids: string[]; target_folder_id: string | null },
): Promise<ClipboardResultOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents/clipboard`,
    { method: "POST", body: payload },
    ClipboardResultOutSchema,
  );
}

export async function listWorkspaceTrash(
  wsId: string,
  params?: { limit?: number; offset?: number },
): Promise<TrashListResponse> {
  const qs = new URLSearchParams();
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/trash${suffix}`,
    { method: "GET" },
    TrashListResponseSchema,
  );
}

export async function restoreWorkspaceDocument(wsId: string, docId: string): Promise<DocumentOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/trash/${encodeURIComponent(docId)}/restore`,
    { method: "POST" },
    DocumentOutSchema,
  );
}

export async function purgeWorkspaceDocument(wsId: string, docId: string): Promise<void> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/trash/${encodeURIComponent(docId)}/purge`,
    { method: "DELETE" },
    null,
  );
}

/* --- Phase 8: Background Jobs, Manual Scan & Notifications --- */

export async function listJobs(params?: {
  ids?: string[];
  status?: JobStatus;
  workspace_id?: string;
  limit?: number;
  offset?: number;
}): Promise<PaginatedJobs> {
  const qs = new URLSearchParams();
  if (params?.ids && params.ids.length > 0) {
    for (const id of params.ids) qs.append("ids", id);
  }
  if (params?.status) qs.set("status", params.status);
  if (params?.workspace_id) qs.set("workspace_id", params.workspace_id);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest(`/jobs${suffix}`, { method: "GET" }, PaginatedJobsSchema);
}

export async function getJob(jobId: string): Promise<JobOut> {
  return apiRequest(`/jobs/${encodeURIComponent(jobId)}`, { method: "GET" }, JobOutSchema);
}

export async function cancelJob(jobId: string): Promise<JobActionResponse> {
  return apiRequest(
    `/jobs/${encodeURIComponent(jobId)}/cancel`,
    { method: "POST" },
    JobActionResponseSchema,
  );
}

export async function retryJob(jobId: string): Promise<JobActionResponse> {
  return apiRequest(
    `/jobs/${encodeURIComponent(jobId)}/retry`,
    { method: "POST" },
    JobActionResponseSchema,
  );
}

export async function triggerDocumentManualScan(
  wsId: string,
  docId: string,
): Promise<ManualScanTriggerOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/documents/${encodeURIComponent(docId)}/scan`,
    { method: "POST" },
    ManualScanTriggerOutSchema,
  );
}

export async function listNotifications(params?: {
  unread_only?: boolean;
  workspace_id?: string;
  limit?: number;
  offset?: number;
}): Promise<PaginatedNotifications> {
  const qs = new URLSearchParams();
  if (params?.unread_only) qs.set("unread_only", "true");
  if (params?.workspace_id) qs.set("workspace_id", params.workspace_id);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest(`/notifications${suffix}`, { method: "GET" }, PaginatedNotificationsSchema);
}

export async function markNotificationRead(notifId: string): Promise<MarkNotificationReadOut> {
  return apiRequest(
    `/notifications/${encodeURIComponent(notifId)}/read`,
    { method: "PATCH" },
    MarkNotificationReadOutSchema,
  );
}

export async function markAllNotificationsRead(workspaceId?: string): Promise<ReadAllNotificationsOut> {
  return apiRequest(
    "/notifications/read-all",
    { method: "POST", body: workspaceId ? { workspace_id: workspaceId } : {} },
    ReadAllNotificationsOutSchema,
  );
}

export async function getNotificationPrefs(): Promise<NotificationPrefsOut> {
  return apiRequest("/me/notifications/prefs", { method: "GET" }, NotificationPrefsOutSchema);
}

export async function updateNotificationPrefs(payload: {
  email_mode?: EmailMode;
  analysis_completed?: boolean;
  review_decided?: boolean;
  submission_flagged?: boolean;
  campaign_schedule?: boolean;
  invites?: boolean;
  large_document?: boolean;
}): Promise<NotificationPrefsOut> {
  return apiRequest(
    "/me/notifications/prefs",
    { method: "PATCH", body: payload },
    NotificationPrefsOutSchema,
  );
}

/* --- Phase 10: Similarity / Plagiarism & Reference Library --- */

export async function getVersionSimilarity(
  docId: string,
  verId: string,
  runNo?: number,
): Promise<SimilarityResultOut> {
  const qs = runNo !== undefined ? `?run_no=${runNo}` : "";
  return apiRequest(
    `/documents/${encodeURIComponent(docId)}/versions/${encodeURIComponent(verId)}/similarity${qs}`,
    { method: "GET" },
    SimilarityResultOutSchema,
  );
}

export async function rerunVersionSimilarity(
  docId: string,
  verId: string,
  outputLanguage?: "vi" | "en",
): Promise<SimilarityRerunOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(docId)}/versions/${encodeURIComponent(verId)}/similarity/rerun`,
    { method: "POST", body: outputLanguage ? { output_language: outputLanguage } : {} },
    SimilarityRerunOutSchema,
  );
}

export async function updateCitationDecision(
  docId: string,
  verId: string,
  matchId: string,
  payload: { accepted_citation: boolean; citation_note?: string | null },
): Promise<CitationDecisionOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(docId)}/versions/${encodeURIComponent(verId)}/similarity/matches/${encodeURIComponent(matchId)}/citation`,
    { method: "PATCH", body: payload },
    CitationDecisionOutSchema,
  );
}

export async function getSimilaritySourcePreview(
  docId: string,
  verId: string,
  matchId: string,
): Promise<SimilaritySourcePreviewOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(docId)}/versions/${encodeURIComponent(verId)}/similarity/matches/${encodeURIComponent(matchId)}/source-preview`,
    { method: "GET" },
    SimilaritySourcePreviewOutSchema,
  );
}

export async function listWorkspaceReferences(
  wsId: string,
  params?: { q?: string; status?: "pending" | "indexed" | "failed"; limit?: number; offset?: number },
): Promise<PaginatedReferencesOut> {
  const qs = new URLSearchParams();
  if (params?.q) qs.set("q", params.q);
  if (params?.status) qs.set("status", params.status);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/references${suffix}`,
    { method: "GET" },
    PaginatedReferencesOutSchema,
  );
}

export async function initReferenceUpload(
  wsId: string,
  payload: {
    title: string;
    source_label?: string | null;
    is_template_exclusion?: boolean;
    original_filename: string;
    mime_type: string;
    size_bytes: number;
  },
): Promise<ReferenceUploadInitOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/references/upload-init`,
    { method: "POST", body: payload },
    ReferenceUploadInitOutSchema,
  );
}

export async function completeReferenceUpload(
  wsId: string,
  refId: string,
  expectedSha256?: string | null,
): Promise<ReferenceDocumentOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/references/${encodeURIComponent(refId)}/complete`,
    { method: "POST", body: expectedSha256 ? { expected_sha256: expectedSha256 } : {} },
    ReferenceDocumentOutSchema,
  );
}

export async function deleteWorkspaceReference(wsId: string, refId: string): Promise<void> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(wsId)}/references/${encodeURIComponent(refId)}`,
    { method: "DELETE" },
    null,
  );
}
