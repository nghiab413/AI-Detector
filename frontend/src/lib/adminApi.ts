/** Typed API client for Phase 13 Analytics, Immutable Audit Logs, Dynamic Settings & Admin Users. */

import { ApiError, apiRequest, silentRefresh } from "./apiClient";
import { getAccessToken } from "./authStore";
import { getActiveLocale } from "../i18n";
import {
  type AdminForceLogoutResponse,
  AdminForceLogoutResponseSchema,
  type AdminOverviewAnalyticsOut,
  AdminOverviewAnalyticsOutSchema,
  type AdminUserActivityResponse,
  AdminUserActivityResponseSchema,
  type AdminUserItemOut,
  AdminUserItemOutSchema,
  type AdminUserListResponse,
  AdminUserListResponseSchema,
  type AuditChainVerifyResponse,
  AuditChainVerifyResponseSchema,
  type AuditLogListResponse,
  AuditLogListResponseSchema,
  type SystemSettingItemOut,
  SystemSettingItemOutSchema,
  type SystemSettingsListResponse,
  SystemSettingsListResponseSchema,
  type WorkspaceAnalyticsOut,
  WorkspaceAnalyticsOutSchema,
} from "../schemas/admin";

function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") {
      qs.set(k, String(v));
    }
  }
  const str = qs.toString();
  return str ? `?${str}` : "";
}

// ── Analytics ───────────────────────────────────────────────────────────────

export async function fetchPersonalAnalytics(params?: {
  date_from?: string;
  date_to?: string;
  tz?: string;
}): Promise<WorkspaceAnalyticsOut> {
  return apiRequest(
    `/analytics/me${buildQuery(params ?? {})}`,
    { method: "GET" },
    WorkspaceAnalyticsOutSchema,
  );
}

export async function fetchWorkspaceAnalytics(
  workspaceId: string,
  params?: { date_from?: string; date_to?: string; tz?: string },
): Promise<WorkspaceAnalyticsOut> {
  return apiRequest(
    `/analytics/workspace/${encodeURIComponent(workspaceId)}${buildQuery(params ?? {})}`,
    { method: "GET" },
    WorkspaceAnalyticsOutSchema,
  );
}

export async function fetchAdminOverviewAnalytics(params?: {
  date_from?: string;
  date_to?: string;
  tz?: string;
}): Promise<AdminOverviewAnalyticsOut> {
  return apiRequest(
    `/admin/analytics/overview${buildQuery(params ?? {})}`,
    { method: "GET" },
    AdminOverviewAnalyticsOutSchema,
  );
}

// ── Audit Logs ──────────────────────────────────────────────────────────────

export async function fetchAdminAuditLogs(params?: {
  workspace_id?: string;
  event_type?: string;
  outcome?: string;
  limit?: number;
  offset?: number;
}): Promise<AuditLogListResponse> {
  return apiRequest(
    `/admin/audit-logs${buildQuery(params ?? {})}`,
    { method: "GET" },
    AuditLogListResponseSchema,
  );
}

export async function verifyAdminAuditChain(): Promise<AuditChainVerifyResponse> {
  return apiRequest(
    "/admin/audit-logs/verify-chain",
    { method: "GET" },
    AuditChainVerifyResponseSchema,
  );
}

export async function downloadAdminAuditLogsCsv(params?: {
  workspace_id?: string;
  event_type?: string;
  outcome?: string;
}): Promise<Blob> {
  const url = `/api/v1/admin/audit-logs/export${buildQuery(params ?? {})}`;
  const doFetch = (): Promise<Response> => {
    const headers: Record<string, string> = { "Accept-Language": getActiveLocale() };
    const token = getAccessToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
    return fetch(url, { method: "GET", credentials: "include", headers });
  };
  let response = await doFetch();
  if (response.status === 401) {
    const refreshed = await silentRefresh();
    if (refreshed) {
      response = await doFetch();
    }
  }
  if (!response.ok) {
    throw new ApiError({
      status: response.status,
      code: "EXPORT_FAILED",
      message: `Export failed (${response.status})`,
    });
  }
  return response.blob();
}

// ── Dynamic System Settings ─────────────────────────────────────────────────

export async function fetchSystemSettings(): Promise<SystemSettingsListResponse> {
  return apiRequest("/admin/settings", { method: "GET" }, SystemSettingsListResponseSchema);
}

export async function updateSystemSetting(
  key: string,
  value: unknown,
): Promise<SystemSettingItemOut> {
  return apiRequest(
    `/admin/settings/${encodeURIComponent(key)}`,
    { method: "PATCH", body: JSON.stringify({ value }) },
    SystemSettingItemOutSchema,
  );
}

// ── Admin User Management ───────────────────────────────────────────────────

export async function fetchAdminUsers(params?: {
  search?: string;
  system_role?: string;
  is_active?: boolean;
  limit?: number;
  offset?: number;
}): Promise<AdminUserListResponse> {
  return apiRequest(
    `/admin/users${buildQuery(params ?? {})}`,
    { method: "GET" },
    AdminUserListResponseSchema,
  );
}

export async function fetchAdminUserActivity(userId: string): Promise<AdminUserActivityResponse> {
  return apiRequest(
    `/admin/users/${encodeURIComponent(userId)}/activity`,
    { method: "GET" },
    AdminUserActivityResponseSchema,
  );
}

export async function updateAdminUserStatus(
  userId: string,
  payload: { is_active: boolean; reason?: string },
): Promise<AdminUserItemOut> {
  return apiRequest(
    `/admin/users/${encodeURIComponent(userId)}/status`,
    { method: "PATCH", body: JSON.stringify(payload) },
    AdminUserItemOutSchema,
  );
}

export async function updateAdminUserRole(
  userId: string,
  payload: { system_role: "admin" | "user"; reason?: string },
): Promise<AdminUserItemOut> {
  return apiRequest(
    `/admin/users/${encodeURIComponent(userId)}/role`,
    { method: "PATCH", body: JSON.stringify(payload) },
    AdminUserItemOutSchema,
  );
}

export async function forceLogoutAdminUser(userId: string): Promise<AdminForceLogoutResponse> {
  return apiRequest(
    `/admin/users/${encodeURIComponent(userId)}/force-logout`,
    { method: "POST" },
    AdminForceLogoutResponseSchema,
  );
}
