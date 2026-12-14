/** Strict Zod schemas for Phase 12 Sharing, PDF+QR/Tabular Exports, API Keys & Webhooks. */

import { z } from "zod";

export const ShareLinkOutSchema = z.object({
  id: z.string().uuid(),
  workspace_id: z.string().uuid(),
  document_id: z.string().uuid(),
  document_version_id: z.string().uuid().nullable(),
  created_by: z.string().uuid(),
  has_password: z.boolean(),
  anonymize_author: z.boolean(),
  include_similarity: z.boolean(),
  max_views: z.number().int().nullable(),
  view_count: z.number().int(),
  expires_at: z.string(),
  revoked_at: z.string().nullable(),
  created_at: z.string(),
});
export type ShareLinkOut = z.infer<typeof ShareLinkOutSchema>;

export const ShareLinkCreateResponseSchema = z.object({
  share_link: ShareLinkOutSchema,
  token: z.string().min(16),
  share_url: z.string().min(1),
});
export type ShareLinkCreateResponse = z.infer<typeof ShareLinkCreateResponseSchema>;

export const ShareLinkListResponseSchema = z.object({
  items: z.array(ShareLinkOutSchema),
});
export type ShareLinkListResponse = z.infer<typeof ShareLinkListResponseSchema>;

export const PublicReportSignalSchema = z.object({
  code: z.string(),
  label: z.string(),
  score: z.number().nullable().optional(),
  severity: z.string(),
});

export const PublicReportDataSchema = z.object({
  document_ref: z.string(),
  title: z.string(),
  author_display: z.string().nullable().optional(),
  anonymized: z.boolean(),
  submission_status: z.string(),
  ai_probability: z.number().nullable().optional(),
  ai_confidence: z.number().nullable().optional(),
  ai_verdict_level: z.string().nullable().optional(),
  ai_explanation: z.string().nullable().optional(),
  signals: z.array(PublicReportSignalSchema),
  similarity_score: z.number().nullable().optional(),
  similarity_included: z.boolean(),
  disclaimer: z.string(),
  exported_at: z.string(),
});
export type PublicReportData = z.infer<typeof PublicReportDataSchema>;

export const PublicReportResponseSchema = z.object({
  password_required: z.boolean(),
  expires_at: z.string(),
  remaining_views: z.number().int().nullable().optional(),
  report: PublicReportDataSchema.nullable(),
});
export type PublicReportResponse = z.infer<typeof PublicReportResponseSchema>;

export const ExportArtifactOutSchema = z.object({
  id: z.string().uuid(),
  workspace_id: z.string().uuid(),
  created_by: z.string().uuid(),
  job_id: z.string().uuid().nullable(),
  export_type: z.enum(["pdf_report", "csv_summary", "xlsx_summary", "evidence_zip"]),
  resource_id: z.string().uuid(),
  status: z.enum(["queued", "running", "completed", "failed"]),
  filename: z.string().nullable(),
  size_bytes: z.number().int().nullable(),
  sha256: z.string().nullable(),
  verify_code: z.string().nullable(),
  verify_url: z.string().nullable(),
  error_code: z.string().nullable(),
  expires_at: z.string(),
  created_at: z.string(),
});
export type ExportArtifactOut = z.infer<typeof ExportArtifactOutSchema>;

export const ExportDownloadResponseSchema = z.object({
  export_id: z.string().uuid(),
  filename: z.string(),
  download_url: z.string().min(1),
  expires_at: z.string(),
});
export type ExportDownloadResponse = z.infer<typeof ExportDownloadResponseSchema>;

export const PublicVerifyResponseSchema = z.object({
  valid: z.boolean(),
  status: z.enum(["valid", "expired", "invalid"]),
  verify_code: z.string(),
  document_ref_short: z.string().nullable(),
  exported_at: z.string().nullable(),
  expires_at: z.string().nullable(),
  ai_probability: z.number().nullable(),
  similarity_score: z.number().nullable(),
  pdf_sha256: z.string().nullable(),
});
export type PublicVerifyResponse = z.infer<typeof PublicVerifyResponseSchema>;

export const ApiKeyOutSchema = z.object({
  id: z.string().uuid(),
  name: z.string(),
  key_prefix: z.string(),
  scopes: z.array(z.string()),
  expires_at: z.string().nullable(),
  last_used_at: z.string().nullable(),
  revoked_at: z.string().nullable(),
  created_at: z.string(),
});
export type ApiKeyOut = z.infer<typeof ApiKeyOutSchema>;

export const ApiKeyCreateResponseSchema = z.object({
  api_key: ApiKeyOutSchema,
  raw_key: z.string().min(16),
});
export type ApiKeyCreateResponse = z.infer<typeof ApiKeyCreateResponseSchema>;

export const ApiKeyListResponseSchema = z.object({
  items: z.array(ApiKeyOutSchema),
});
export type ApiKeyListResponse = z.infer<typeof ApiKeyListResponseSchema>;

export const WebhookOutSchema = z.object({
  id: z.string().uuid(),
  workspace_id: z.string().uuid(),
  url: z.string(),
  events: z.array(z.string()),
  is_active: z.boolean(),
  created_by: z.string().uuid(),
  created_at: z.string(),
  updated_at: z.string(),
});
export type WebhookOut = z.infer<typeof WebhookOutSchema>;

export const WebhookCreateResponseSchema = z.object({
  webhook: WebhookOutSchema,
  signing_secret: z.string().min(16),
});
export type WebhookCreateResponse = z.infer<typeof WebhookCreateResponseSchema>;

export const WebhookListResponseSchema = z.object({
  items: z.array(WebhookOutSchema),
});
export type WebhookListResponse = z.infer<typeof WebhookListResponseSchema>;

export const WebhookDeliveryOutSchema = z.object({
  id: z.string().uuid(),
  webhook_id: z.string().uuid(),
  event_type: z.string(),
  event_id: z.string().uuid(),
  attempt_no: z.number().int(),
  status: z.enum(["pending", "delivered", "retrying", "failed"]),
  http_status: z.number().int().nullable(),
  response_snippet: z.string().nullable(),
  error_reason: z.string().nullable(),
  next_retry_at: z.string().nullable(),
  created_at: z.string(),
  finished_at: z.string().nullable(),
});
export type WebhookDeliveryOut = z.infer<typeof WebhookDeliveryOutSchema>;

export const WebhookDeliveryListResponseSchema = z.object({
  items: z.array(WebhookDeliveryOutSchema),
});
export type WebhookDeliveryListResponse = z.infer<typeof WebhookDeliveryListResponseSchema>;
