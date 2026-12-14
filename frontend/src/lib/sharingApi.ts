/** API client for Phase 12 Share Links, PDF+QR/Tabular Exports, API Keys & Webhooks. */

import { apiRequest } from "./apiClient";
import {
  type ApiKeyCreateResponse,
  ApiKeyCreateResponseSchema,
  type ApiKeyListResponse,
  ApiKeyListResponseSchema,
  type ExportArtifactOut,
  ExportArtifactOutSchema,
  type ExportDownloadResponse,
  ExportDownloadResponseSchema,
  type PublicReportResponse,
  PublicReportResponseSchema,
  type PublicVerifyResponse,
  PublicVerifyResponseSchema,
  type ShareLinkCreateResponse,
  ShareLinkCreateResponseSchema,
  type ShareLinkListResponse,
  ShareLinkListResponseSchema,
  type WebhookCreateResponse,
  WebhookCreateResponseSchema,
  type WebhookDeliveryListResponse,
  WebhookDeliveryListResponseSchema,
  type WebhookDeliveryOut,
  WebhookDeliveryOutSchema,
  type WebhookListResponse,
  WebhookListResponseSchema,
  type WebhookOut,
  WebhookOutSchema,
} from "../schemas/sharing";

// ── Share Links ─────────────────────────────────────────────────────────────

export async function createShareLink(
  documentId: string,
  payload: {
    document_version_id?: string | null;
    password?: string | null;
    expires_in_days: number;
    max_views?: number | null;
    anonymize_author: boolean;
    include_similarity: boolean;
  },
): Promise<ShareLinkCreateResponse> {
  return apiRequest(
    `/documents/${encodeURIComponent(documentId)}/share-links`,
    { method: "POST", body: JSON.stringify(payload) },
    ShareLinkCreateResponseSchema,
  );
}

export async function listShareLinks(documentId: string): Promise<ShareLinkListResponse> {
  return apiRequest(
    `/documents/${encodeURIComponent(documentId)}/share-links`,
    { method: "GET" },
    ShareLinkListResponseSchema,
  );
}

export async function revokeShareLink(documentId: string, shareId: string): Promise<void> {
  await apiRequest(
    `/documents/${encodeURIComponent(documentId)}/share-links/${encodeURIComponent(shareId)}`,
    { method: "DELETE" },
    null,
  );
}

export async function fetchPublicReport(token: string): Promise<PublicReportResponse> {
  return apiRequest(
    `/public/reports/${encodeURIComponent(token)}`,
    { method: "GET", auth: false },
    PublicReportResponseSchema,
  );
}

export async function unlockPublicReport(
  token: string,
  password: string,
): Promise<PublicReportResponse> {
  return apiRequest(
    `/public/reports/${encodeURIComponent(token)}`,
    { method: "POST", body: JSON.stringify({ password }), auth: false },
    PublicReportResponseSchema,
  );
}

// ── Exports & QR Verification ───────────────────────────────────────────────

export async function requestPdfExport(
  documentId: string,
  payload: {
    document_version_id?: string | null;
    anonymize_author: boolean;
    include_similarity: boolean;
    locale: "vi" | "en";
  },
): Promise<ExportArtifactOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(documentId)}/exports/pdf`,
    { method: "POST", body: JSON.stringify(payload) },
    ExportArtifactOutSchema,
  );
}

export async function requestTabularExport(
  workspaceId: string,
  payload: {
    format: "csv" | "xlsx" | "evidence_zip";
    campaign_id?: string | null;
    status?: string | null;
    locale: "vi" | "en";
  },
): Promise<ExportArtifactOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/exports/tabular`,
    { method: "POST", body: JSON.stringify(payload) },
    ExportArtifactOutSchema,
  );
}

export async function getExportStatus(exportId: string): Promise<ExportArtifactOut> {
  return apiRequest(
    `/exports/${encodeURIComponent(exportId)}`,
    { method: "GET" },
    ExportArtifactOutSchema,
  );
}

export async function getExportDownloadUrl(exportId: string): Promise<ExportDownloadResponse> {
  return apiRequest(
    `/exports/${encodeURIComponent(exportId)}/download`,
    { method: "GET" },
    ExportDownloadResponseSchema,
  );
}

export async function verifyPublicPdfCode(verifyCode: string): Promise<PublicVerifyResponse> {
  return apiRequest(
    `/public/verify/${encodeURIComponent(verifyCode)}`,
    { method: "GET", auth: false },
    PublicVerifyResponseSchema,
  );
}

// ── Personal API Keys ───────────────────────────────────────────────────────

export async function createApiKey(payload: {
  name: string;
  scopes: string[];
  expires_in_days?: number | null;
}): Promise<ApiKeyCreateResponse> {
  return apiRequest(
    "/api-keys",
    { method: "POST", body: JSON.stringify(payload) },
    ApiKeyCreateResponseSchema,
  );
}

export async function listApiKeys(): Promise<ApiKeyListResponse> {
  return apiRequest("/api-keys", { method: "GET" }, ApiKeyListResponseSchema);
}

export async function revokeApiKey(keyId: string): Promise<void> {
  await apiRequest(`/api-keys/${encodeURIComponent(keyId)}`, { method: "DELETE" }, null);
}

// ── Workspace Webhooks ──────────────────────────────────────────────────────

export async function createWebhook(
  workspaceId: string,
  payload: { url: string; events: string[] },
): Promise<WebhookCreateResponse> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/webhooks`,
    { method: "POST", body: JSON.stringify(payload) },
    WebhookCreateResponseSchema,
  );
}

export async function listWebhooks(workspaceId: string): Promise<WebhookListResponse> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/webhooks`,
    { method: "GET" },
    WebhookListResponseSchema,
  );
}

export async function updateWebhook(
  workspaceId: string,
  webhookId: string,
  payload: { url?: string; events?: string[]; is_active?: boolean },
): Promise<WebhookOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/webhooks/${encodeURIComponent(webhookId)}`,
    { method: "PATCH", body: JSON.stringify(payload) },
    WebhookOutSchema,
  );
}

export async function deleteWebhook(workspaceId: string, webhookId: string): Promise<void> {
  await apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/webhooks/${encodeURIComponent(webhookId)}`,
    { method: "DELETE" },
    null,
  );
}

export async function testWebhook(
  workspaceId: string,
  webhookId: string,
): Promise<WebhookDeliveryOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/webhooks/${encodeURIComponent(webhookId)}/test`,
    { method: "POST" },
    WebhookDeliveryOutSchema,
  );
}

export async function listWebhookDeliveries(
  workspaceId: string,
  webhookId: string,
): Promise<WebhookDeliveryListResponse> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/webhooks/${encodeURIComponent(webhookId)}/deliveries`,
    { method: "GET" },
    WebhookDeliveryListResponseSchema,
  );
}

export async function replayWebhookDelivery(
  workspaceId: string,
  webhookId: string,
  deliveryId: string,
): Promise<WebhookDeliveryOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/webhooks/${encodeURIComponent(webhookId)}/deliveries/${encodeURIComponent(deliveryId)}/replay`,
    { method: "POST" },
    WebhookDeliveryOutSchema,
  );
}
