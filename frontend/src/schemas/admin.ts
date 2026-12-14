/** Strict Zod schemas for Phase 13 Analytics, Immutable Audit Logs, Dynamic Settings & Admin Users. */

import { z } from "zod";

export const DailyCountPointSchema = z.object({
  date: z.string(),
  total: z.number().int(),
  clean: z.number().int(),
  suspicious: z.number().int(),
  flagged: z.number().int(),
});

export const ClassificationBreakdownSchema = z.object({
  clean: z.number().int(),
  suspicious: z.number().int(),
  flagged: z.number().int(),
  unscored: z.number().int(),
});

export const TopActivityItemSchema = z.object({
  id: z.string().uuid(),
  label: z.string(),
  submissions_count: z.number().int(),
  flagged_count: z.number().int(),
});

export const WorkspaceAnalyticsOutSchema = z.object({
  scope: z.enum(["workspace", "personal"]),
  workspace_id: z.string().uuid().nullable().optional(),
  timezone: z.string(),
  date_from: z.string(),
  date_to: z.string(),
  total_documents: z.number().int(),
  storage_bytes: z.number().int(),
  ai_classification: ClassificationBreakdownSchema,
  avg_ai_probability: z.number().nullable().optional(),
  avg_similarity_score: z.number().nullable().optional(),
  late_rate_pct: z.number(),
  approved_count: z.number().int(),
  rejected_count: z.number().int(),
  appealed_count: z.number().int(),
  avg_review_sla_hours: z.number().nullable().optional(),
  daily_series: z.array(DailyCountPointSchema),
  top_campaigns: z.array(TopActivityItemSchema),
  top_users: z.array(TopActivityItemSchema),
});
export type WorkspaceAnalyticsOut = z.infer<typeof WorkspaceAnalyticsOutSchema>;

export const QueueStatsOutSchema = z.object({
  queue_name: z.string(),
  queued: z.number().int(),
  running: z.number().int(),
  completed: z.number().int(),
  failed: z.number().int(),
  failure_rate_pct: z.number(),
  avg_duration_seconds: z.number().nullable().optional(),
});

export const AdminOverviewAnalyticsOutSchema = z.object({
  timezone: z.string(),
  date_from: z.string(),
  date_to: z.string(),
  total_users: z.number().int(),
  active_users: z.number().int(),
  total_workspaces: z.number().int(),
  total_campaigns: z.number().int(),
  total_documents: z.number().int(),
  storage_bytes: z.number().int(),
  ai_classification: ClassificationBreakdownSchema,
  daily_series: z.array(DailyCountPointSchema),
  queues: z.array(QueueStatsOutSchema),
  top_workspaces: z.array(TopActivityItemSchema),
  top_users: z.array(TopActivityItemSchema),
});
export type AdminOverviewAnalyticsOut = z.infer<typeof AdminOverviewAnalyticsOutSchema>;

export const AuditLogOutSchema = z.object({
  id: z.string().uuid(),
  actor_user_id: z.string().uuid().nullable(),
  workspace_id: z.string().uuid().nullable().optional(),
  event_type: z.string(),
  resource_type: z.string().nullable(),
  resource_id: z.string().uuid().nullable(),
  outcome: z.enum(["success", "failure", "blocked"]),
  request_id: z.string().nullable(),
  ip_hash: z.string().nullable(),
  event_metadata: z.record(z.string(), z.unknown()),
  before_json: z.record(z.string(), z.unknown()).nullable().optional(),
  after_json: z.record(z.string(), z.unknown()).nullable().optional(),
  prev_hash: z.string().nullable().optional(),
  entry_hash: z.string().nullable().optional(),
  created_at: z.string(),
});
export type AuditLogOut = z.infer<typeof AuditLogOutSchema>;

export const AuditLogListResponseSchema = z.object({
  items: z.array(AuditLogOutSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type AuditLogListResponse = z.infer<typeof AuditLogListResponseSchema>;

export const AuditChainVerifyResponseSchema = z.object({
  valid: z.boolean(),
  checked_count: z.number().int(),
  first_broken_id: z.string().uuid().nullable().optional(),
  reason: z.string().nullable().optional(),
});
export type AuditChainVerifyResponse = z.infer<typeof AuditChainVerifyResponseSchema>;

export const SystemSettingItemOutSchema = z.object({
  key: z.string(),
  value: z.unknown(),
  default_value: z.unknown(),
  value_type: z.enum(["bool", "int", "str", "string_list"]),
  category: z.enum(["registration_upload", "thresholds", "quotas_retention", "email"]),
  updated_by: z.string().uuid().nullable().optional(),
  updated_at: z.string().nullable().optional(),
});
export type SystemSettingItemOut = z.infer<typeof SystemSettingItemOutSchema>;

export const SystemSettingsListResponseSchema = z.object({
  nginx_max_body_mb: z.number().int(),
  items: z.array(SystemSettingItemOutSchema),
});
export type SystemSettingsListResponse = z.infer<typeof SystemSettingsListResponseSchema>;

export const AdminUserItemOutSchema = z.object({
  id: z.string().uuid(),
  email: z.string(),
  display_name: z.string().nullable().optional(),
  system_role: z.enum(["admin", "user"]),
  is_active: z.boolean(),
  email_verified_at: z.string().nullable().optional(),
  locale: z.string(),
  workspace_count: z.number().int(),
  created_at: z.string(),
  last_login_at: z.string().nullable().optional(),
});
export type AdminUserItemOut = z.infer<typeof AdminUserItemOutSchema>;

export const AdminUserListResponseSchema = z.object({
  items: z.array(AdminUserItemOutSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});
export type AdminUserListResponse = z.infer<typeof AdminUserListResponseSchema>;

export const AdminUserLoginEventOutSchema = z.object({
  id: z.string().uuid(),
  method: z.string(),
  outcome: z.string(),
  device_summary: z.string().nullable().optional(),
  region_approx: z.string().nullable().optional(),
  is_new_device: z.boolean(),
  created_at: z.string(),
});

export const AdminUserActivityResponseSchema = z.object({
  user_id: z.string().uuid(),
  active_sessions_count: z.number().int(),
  active_api_keys_count: z.number().int(),
  recent_logins: z.array(AdminUserLoginEventOutSchema),
});
export type AdminUserActivityResponse = z.infer<typeof AdminUserActivityResponseSchema>;

export const AdminForceLogoutResponseSchema = z.object({
  user_id: z.string().uuid(),
  revoked_sessions: z.number().int(),
});
export type AdminForceLogoutResponse = z.infer<typeof AdminForceLogoutResponseSchema>;
