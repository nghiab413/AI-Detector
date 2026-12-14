/**
 * Same-origin /api/v1 HTTP client with Zod runtime validation, CSRF headers,
 * and single-flight 401 silent refresh via HttpOnly refresh cookie.
 */

import type { ZodType } from "zod";
import { translateErrorCode } from "../i18n/vi";
import {
  type AdminDashboardSummary,
  AdminDashboardSummarySchema,
  type AdminAccountOut,
  AdminAccountOutSchema,
  type PaginatedAdminAccounts,
  PaginatedAdminAccountsSchema,
  type AnalysisResult,
  AnalysisResultSchema,
  type AuthTokenResponse,
  AuthTokenResponseSchema,
  type ChatSessionDetail,
  ChatSessionDetailSchema,
  type ChatSessionOut,
  ChatSessionOutSchema,
  ErrorResponseSchema,
  type FileDownloadUrlResponse,
  FileDownloadUrlResponseSchema,
  type FileOut,
  FileOutSchema,
  type PaginatedAnalyses,
  PaginatedAnalysesSchema,
  type PaginatedFiles,
  PaginatedFilesSchema,
  type PresignUploadResponse,
  PresignUploadResponseSchema,
  type RegisterResponse,
  RegisterResponseSchema,
  type UserPublic,
  UserPublicSchema,
} from "../schemas/api";
import {
  clearAuthSession,
  getAccessToken,
  getCsrfToken,
  markAuthInitialized,
  readCsrfCookie,
  setAuthSession,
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

  constructor(params: {
    status: number;
    code: string;
    message: string;
    details?: FieldError[];
    retryAfter?: number | null;
  }) {
    super(params.message);
    this.name = "ApiError";
    this.status = params.status;
    this.code = params.code;
    this.details = params.details ?? [];
    this.retryAfter = params.retryAfter ?? null;
  }
}

let inflightRefresh: Promise<boolean> | null = null;

async function parseErrorResponse(response: Response): Promise<ApiError> {
  const retryRaw = response.headers.get("retry-after");
  const retryAfter = retryRaw ? Number.parseInt(retryRaw, 10) : null;
  const safeRetry = retryAfter !== null && Number.isFinite(retryAfter) ? retryAfter : null;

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
        : response.status === 429
          ? "RATE_LIMITED"
          : "INTERNAL_ERROR";

  return new ApiError({
    status: response.status,
    code: fallbackCode,
    message: translateErrorCode(fallbackCode),
    retryAfter: safeRetry,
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

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  auth?: boolean;
  csrf?: boolean;
  allowRefreshRetry?: boolean;
  signal?: AbortSignal;
}

async function rawApiFetch(path: string, options: RequestOptions): Promise<Response> {
  const headers: Record<string, string> = {};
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

async function apiRequest<T>(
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
      message: "Phản hồi từ máy chủ không khớp định dạng mong đợi.",
    });
  }
  return parsed.data;
}

async function downloadApiRequest(path: string): Promise<Blob> {
  let response = await rawApiFetch(path, { method: "GET" });
  if (response.status === 401) {
    const refreshed = await silentRefresh();
    if (refreshed) {
      response = await rawApiFetch(path, { method: "GET" });
    }
  }
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.blob();
}

// --- Auth & Account ---

export async function registerUser(email: string, password: string): Promise<RegisterResponse> {
  return apiRequest(
    "/auth/register",
    { method: "POST", body: { email, password }, auth: false, allowRefreshRetry: false },
    RegisterResponseSchema,
  );
}

export async function loginUser(email: string, password: string): Promise<AuthTokenResponse> {
  const result = await apiRequest(
    "/auth/login",
    { method: "POST", body: { email, password }, auth: false, allowRefreshRetry: false },
    AuthTokenResponseSchema,
  );
  setAuthSession(result);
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
  return apiRequest("/auth/me", { method: "GET" }, UserPublicSchema);
}

export async function deleteAccount(password: string): Promise<void> {
  await apiRequest("/account", { method: "DELETE", body: { password } }, null);
  clearAuthSession();
}

export async function changePassword(
  currentPassword: string,
  newPassword: string,
): Promise<void> {
  await apiRequest(
    "/auth/change-password",
    {
      method: "POST",
      body: {
        current_password: currentPassword,
        new_password: newPassword,
      },
      csrf: true,
      allowRefreshRetry: false,
    },
    null,
  );
  clearAuthSession();
}

// --- Files ---

export async function presignUpload(params: {
  filename: string;
  content_type: string;
  size_bytes: number;
}): Promise<PresignUploadResponse> {
  return apiRequest(
    "/files/presign-upload",
    { method: "POST", body: params },
    PresignUploadResponseSchema,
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

export async function createAnalysis(fileId: string): Promise<AnalysisResult> {
  return apiRequest(
    "/analyses",
    { method: "POST", body: { file_id: fileId } },
    AnalysisResultSchema,
  );
}

export async function listAnalyses(params: {
  status?: string;
  file_category?: string;
  sort_by?: "created_at" | "ai_probability" | "manipulation_probability";
  sort_order?: "asc" | "desc";
  limit?: number;
  offset?: number;
  search?: string;
  date_from?: string;
  date_to?: string;
  confidence_min?: number;
  confidence_max?: number;
}): Promise<PaginatedAnalyses> {
  const search = new URLSearchParams();
  if (params.status) search.set("status", params.status);
  if (params.file_category) search.set("file_category", params.file_category);
  if (params.sort_by) search.set("sort_by", params.sort_by);
  if (params.sort_order) search.set("sort_order", params.sort_order);
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  if (params.offset !== undefined) search.set("offset", String(params.offset));
  if (params.search) search.set("search", params.search);
  if (params.date_from) search.set("date_from", params.date_from);
  if (params.date_to) search.set("date_to", params.date_to);
  if (params.confidence_min !== undefined) {
    search.set("confidence_min", String(params.confidence_min));
  }
  if (params.confidence_max !== undefined) {
    search.set("confidence_max", String(params.confidence_max));
  }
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

export async function deleteAllAnalyses(): Promise<void> {
  return apiRequest("/analyses", { method: "DELETE" }, null);
}

// --- Admin ---

export async function getAdminDashboard(): Promise<AdminDashboardSummary> {
  return apiRequest("/admin/dashboard", { method: "GET" }, AdminDashboardSummarySchema);
}

export async function listAdminAccounts(params: {
  search?: string;
  limit?: number;
  offset?: number;
}): Promise<PaginatedAdminAccounts> {
  const search = new URLSearchParams();
  if (params.search) search.set("search", params.search);
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  if (params.offset !== undefined) search.set("offset", String(params.offset));
  const qs = search.toString();
  return apiRequest(
    `/admin/accounts${qs ? `?${qs}` : ""}`,
    { method: "GET" },
    PaginatedAdminAccountsSchema,
  );
}

export async function setAdminAccountActive(
  userId: string,
  isActive: boolean,
): Promise<AdminAccountOut> {
  return apiRequest(
    `/admin/accounts/${encodeURIComponent(userId)}`,
    { method: "PATCH", body: { is_active: isActive } },
    AdminAccountOutSchema,
  );
}

export async function downloadAnalysisReport(analysisId: string): Promise<Blob> {
  return downloadApiRequest(
    `/analyses/${encodeURIComponent(analysisId)}/report.pdf`,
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
