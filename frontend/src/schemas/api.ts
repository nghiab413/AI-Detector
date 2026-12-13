/** Strict Zod schemas mirroring backend Pydantic v2 API contracts. */

import { z } from "zod";

export const ErrorDetailSchema = z.object({
  field: z.string().nullable().optional(),
  message: z.string(),
});

export const ErrorResponseSchema = z.object({
  error: z.object({
    code: z.string(),
    message: z.string(),
    request_id: z.string(),
    details: z.array(ErrorDetailSchema).nullable().optional(),
  }),
});

export const WorkspaceRoleSchema = z.enum(["reviewer", "author", "member", "guest"]);
export type WorkspaceRole = z.infer<typeof WorkspaceRoleSchema>;

export const WorkspaceMembershipSchema = z.object({
  workspace_id: z.string().min(1),
  workspace_name: z.string(),
  workspace_slug: z.string(),
  role: WorkspaceRoleSchema,
  is_owner: z.boolean().default(false),
});
export type WorkspaceMembership = z.infer<typeof WorkspaceMembershipSchema>;

export const UserPublicSchema = z.object({
  id: z.string().min(1),
  email: z.string().email(),
  role: z.enum(["user", "admin"]),
  system_role: z.enum(["user", "admin"]).default("user"),
  display_name: z.string().nullable().optional(),
  timezone: z.string().default("Asia/Ho_Chi_Minh"),
  locale: z.string().default("vi"),
  week_start: z.enum(["auto", "monday", "sunday"]).default("auto"),
  email_verified_at: z.string().nullable().optional(),
  has_password: z.boolean().optional(),
  memberships: z.array(WorkspaceMembershipSchema).default([]),
  created_at: z.string(),
});

export const RegisterResponseSchema = z.object({
  status: z.literal("accepted"),
  message: z.string(),
});

export const AuthTokenResponseSchema = z.object({
  access_token: z.string().min(1),
  token_type: z.literal("bearer"),
  expires_in: z.number().int().positive(),
  user: UserPublicSchema,
  csrf_token: z.string().min(1),
});

export const FileCategorySchema = z.enum(["image", "pdf", "docx"]);
export const FileStatusSchema = z.enum(["pending", "uploaded", "validating", "ready", "rejected"]);
export const AiDisclosureLevelSchema = z.enum([
  "none",
  "grammar_only",
  "outline_brainstorm",
  "assisted_draft",
  "co_authored",
]);
export const DisclosureAlignmentStatusSchema = z.enum([
  "not_disclosed",
  "pending_analysis",
  "low_confidence",
  "consistent",
  "mismatch_moderate",
  "mismatch_high",
]);

export const PresignUploadResponseSchema = z.object({
  file_id: z.string().min(1),
  upload_url: z.string().min(1),
  method: z.literal("PUT"),
  headers: z.record(z.string(), z.string()),
  expires_at: z.string(),
});

export const FileOutSchema = z.object({
  id: z.string().min(1),
  original_filename: z.string(),
  file_category: FileCategorySchema,
  detected_mime: z.string().nullable(),
  actual_size: z.number().int().nullable(),
  status: FileStatusSchema,
  reject_reason: z.string().nullable(),
  ai_disclosure_level: AiDisclosureLevelSchema.nullable().optional(),
  ai_disclosure_tools: z.string().nullable().optional(),
  ai_disclosure_note: z.string().nullable().optional(),
  ai_disclosed_at: z.string().nullable().optional(),
  expires_at: z.string(),
  created_at: z.string(),
});

export const FileDownloadUrlResponseSchema = z.object({
  download_url: z.string().min(1),
  expires_at: z.string(),
});

export const PaginatedFilesSchema = z.object({
  items: z.array(FileOutSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
});

export const AnalysisStatusSchema = z.enum(["queued", "running", "done", "failed"]);
export const VerdictLevelSchema = z.enum(["low", "medium", "high"]);
export const SignalAxisSchema = z.enum(["ai"]);
export const SignalStatusSchema = z.enum(["ok", "n/a", "error"]);

export const SignalOutSchema = z.object({
  signal_name: z.string(),
  display_name: z.string(),
  target_axis: SignalAxisSchema,
  value: z.number().min(0).max(1).nullable(),
  weight: z.number().min(0).max(1),
  effective_weight: z.number().min(0).max(1),
  status: SignalStatusSchema,
  evidence: z.string(),
  details: z.record(z.string(), z.unknown()).default({}),
});

export const RemediationStepSchema = z.object({
  title: z.string(),
  description: z.string(),
  priority: z.enum(["low", "medium", "high"]),
});

export const SuspiciousSpanSchema = z.object({
  start: z.number().int().nonnegative(),
  end: z.number().int().nonnegative(),
  reason: z.string(),
  severity: z.enum(["low", "medium", "high"]),
});

export const DerivedArtifactSchema = z.object({
  kind: z.string(),
  label: z.string(),
  url: z.string().min(1),
  expires_at: z.string(),
});

export const AiDisclosureComparisonSchema = z.object({
  level: AiDisclosureLevelSchema.nullable().default(null),
  tools: z.string().nullable().default(null),
  note: z.string().nullable().default(null),
  disclosed_at: z.string().nullable().default(null),
  alignment_status: DisclosureAlignmentStatusSchema.default("not_disclosed"),
});

export const FalsePositiveRiskLevelSchema = z.enum(["low", "medium", "high"]);
export const FalsePositiveFactorCodeSchema = z.enum([
  "low_signal_confidence",
  "conflicting_signals",
  "partial_signal_coverage",
  "short_text_sample",
  "stripped_image_metadata",
  "formal_academic_style",
]);

export const FalsePositiveFactorSchema = z.object({
  code: FalsePositiveFactorCodeSchema,
  severity: FalsePositiveRiskLevelSchema,
  metric: z.string().nullable().default(null),
});

export const FalsePositiveGuardSchema = z.object({
  risk_level: FalsePositiveRiskLevelSchema.default("low"),
  review_recommended: z.boolean().default(false),
  factors: z.array(FalsePositiveFactorSchema).default([]),
});

export const AnalysisResultSchema = z.object({
  id: z.string().min(1),
  file_id: z.string().min(1),
  status: AnalysisStatusSchema,
  progress: z.number().int().min(0).max(100),
  algorithm_version: z.string(),
  ai_probability: z.number().min(0).max(100).nullable(),
  confidence: z.number().min(0).max(100).nullable(),
  verdict_level: VerdictLevelSchema.nullable(),
  disclaimer: z.string(),
  signals: z.array(SignalOutSchema).default([]),
  explanation: z.string().nullable(),
  remediation: z.array(RemediationStepSchema).default([]),
  limitations: z.array(z.string()).default([]),
  suspicious_spans: z.array(SuspiciousSpanSchema).default([]),
  artifacts: z.array(DerivedArtifactSchema).default([]),
  ai_disclosure: AiDisclosureComparisonSchema.nullable().optional(),
  false_positive_guard: FalsePositiveGuardSchema.nullable().optional(),
  error_code: z.string().nullable(),
  created_at: z.string(),
  completed_at: z.string().nullable(),
});

export const AnalysisListItemSchema = z.object({
  id: z.string().min(1),
  file_id: z.string().min(1),
  file_category: FileCategorySchema,
  original_filename: z.string(),
  status: AnalysisStatusSchema,
  progress: z.number().int().min(0).max(100),
  algorithm_version: z.string(),
  ai_probability: z.number().min(0).max(100).nullable(),
  confidence: z.number().min(0).max(100).nullable(),
  verdict_level: VerdictLevelSchema.nullable(),
  ai_disclosure_level: AiDisclosureLevelSchema.nullable().optional(),
  disclosure_alignment: DisclosureAlignmentStatusSchema.optional().default("not_disclosed"),
  error_code: z.string().nullable(),
  created_at: z.string(),
  completed_at: z.string().nullable(),
});

export const PaginatedAnalysesSchema = z.object({
  items: z.array(AnalysisListItemSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
});

export const ChatSessionOutSchema = z.object({
  id: z.string().min(1),
  analysis_id: z.string().min(1),
  title: z.string(),
  message_count: z.number().int().nonnegative(),
  created_at: z.string(),
  updated_at: z.string(),
});

export const ChatMessageOutSchema = z.object({
  id: z.string().min(1),
  role: z.enum(["user", "assistant"]),
  content: z.string(),
  truncated: z.boolean(),
  created_at: z.string(),
});

export const ChatSessionDetailSchema = ChatSessionOutSchema.extend({
  messages: z.array(ChatMessageOutSchema).default([]),
});

export const SseTokenEventSchema = z.object({
  delta: z.string(),
});

export const SseDoneEventSchema = z.object({
  message_id: z.string().min(1),
  truncated: z.boolean(),
  token_count: z.number().int().nonnegative(),
});

export const SseErrorEventSchema = z.object({
  code: z.string(),
  message: z.string(),
});

export const AcceptedMessageResponseSchema = z.object({
  status: z.string(),
  message: z.string(),
});

export const ProfileOutSchema = UserPublicSchema.extend({
  bio: z.string().nullable().optional(),
  avatar_url: z.string().nullable().optional(),
});

export const AvatarInitResponseSchema = z.object({
  object_key: z.string(),
  upload_url: z.string().url(),
  method: z.literal("PUT").default("PUT"),
  headers: z.record(z.string(), z.string()),
  expires_at: z.string(),
});

export const LoginMethodSchema = z.enum(["password", "google", "facebook"]);
export const LoginOutcomeSchema = z.enum(["success", "failed", "locked"]);

export const LoginEventOutSchema = z.object({
  id: z.string(),
  email_masked: z.string(),
  method: LoginMethodSchema,
  outcome: LoginOutcomeSchema,
  region_approx: z.string().nullable().optional(),
  device_summary: z.string().nullable().optional(),
  user_agent_short: z.string().nullable().optional(),
  is_new_device: z.boolean(),
  created_at: z.string(),
});

export const PaginatedLoginActivitySchema = z.object({
  items: z.array(LoginEventOutSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
});

export const DailyLoginBucketSchema = z.object({
  date: z.string(),
  success: z.number().int().nonnegative(),
  failed: z.number().int().nonnegative(),
});

export const DeviceStatSchema = z.object({
  device_summary: z.string(),
  count: z.number().int().nonnegative(),
});

export const LoginStatsOutSchema = z.object({
  days: z.number().int().positive(),
  total_logins: z.number().int().nonnegative(),
  failed_logins: z.number().int().nonnegative(),
  unusual_logins: z.number().int().nonnegative(),
  daily_series: z.array(DailyLoginBucketSchema),
  top_devices: z.array(DeviceStatSchema),
  recent_unusual: z.array(LoginEventOutSchema),
});

export const ActiveSessionOutSchema = z.object({
  family_id: z.string(),
  device_summary: z.string().nullable().optional(),
  user_agent_short: z.string().nullable().optional(),
  created_at: z.string(),
  expires_at: z.string(),
  is_current: z.boolean().default(false),
});

export const ActiveSessionsResponseSchema = z.object({
  items: z.array(ActiveSessionOutSchema),
  current_family_id: z.string().nullable().optional(),
});

export const OAuthProviderSchema = z.enum(["google", "facebook"]);

export const OAuthIdentityOutSchema = z.object({
  provider: OAuthProviderSchema,
  email_at_link: z.string().nullable().optional(),
  created_at: z.string(),
});

export const LinkedOAuthAccountsResponseSchema = z.object({
  has_password: z.boolean(),
  can_unlink: z.boolean(),
  items: z.array(OAuthIdentityOutSchema),
});

export const OAuthLinkStartResponseSchema = z.object({
  authorize_url: z.string().url(),
});

// --- Workspaces, Members & Invites (Phase 5) ---

export const WorkspaceTypeSchema = z.enum(["class", "department", "team"]);
export const InviteTypeSchema = z.enum(["email", "code"]);

export const WorkspaceSummarySchema = z.object({
  id: z.string().min(1),
  name: z.string(),
  slug: z.string(),
  workspace_type: WorkspaceTypeSchema,
  description: z.string().nullable().optional(),
  timezone: z.string(),
  cover_url: z.string().nullable().optional(),
  allow_cross_workspace_matching: z.boolean(),
  default_ai_flag_threshold: z.number().int(),
  default_similarity_flag_threshold: z.number().int(),
  retention_days: z.number().int(),
  my_role: WorkspaceRoleSchema,
  my_is_owner: z.boolean(),
  member_count: z.number().int().nonnegative(),
  created_at: z.string(),
  updated_at: z.string(),
});

export const WorkspaceListResponseSchema = z.object({
  items: z.array(WorkspaceSummarySchema),
});

export const WorkspaceCoverInitResponseSchema = z.object({
  object_key: z.string().min(1),
  upload_url: z.string().url(),
  method: z.literal("PUT").default("PUT"),
  headers: z.record(z.string(), z.string()),
  expires_at: z.string(),
});

export const WorkspaceMemberOutSchema = z.object({
  user_id: z.string().min(1),
  email: z.string().email(),
  display_name: z.string().nullable().optional(),
  avatar_url: z.string().nullable().optional(),
  role: WorkspaceRoleSchema,
  is_owner: z.boolean(),
  joined_at: z.string(),
});

export const PaginatedWorkspaceMembersSchema = z.object({
  items: z.array(WorkspaceMemberOutSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
});

export const WorkspaceInviteOutSchema = z.object({
  id: z.string().min(1),
  workspace_id: z.string().min(1),
  invite_type: InviteTypeSchema,
  target_email: z.string().nullable().optional(),
  code_hint: z.string().nullable().optional(),
  role: WorkspaceRoleSchema,
  max_uses: z.number().int().positive(),
  use_count: z.number().int().nonnegative(),
  expires_at: z.string(),
  revoked_at: z.string().nullable().optional(),
  created_at: z.string(),
  invite_code: z.string().nullable().optional(),
});

export const WorkspaceInviteListResponseSchema = z.object({
  items: z.array(WorkspaceInviteOutSchema),
});

export const AcceptInviteResponseSchema = z.object({
  workspace: WorkspaceSummarySchema,
  joined_role: WorkspaceRoleSchema,
});

// --- Phase 6: Campaigns & Calendar ---

export const CampaignStatusSchema = z.enum(["draft", "open", "closed", "archived"]);
export const CampaignColorSchema = z.enum([
  "indigo",
  "teal",
  "amber",
  "rose",
  "emerald",
  "sky",
  "violet",
  "slate",
]);

export const CampaignOutSchema = z.object({
  id: z.string().min(1),
  workspace_id: z.string().min(1),
  title: z.string(),
  description: z.string().nullable().optional(),
  status: CampaignStatusSchema,
  start_at: z.string(),
  deadline: z.string(),
  end_at: z.string(),
  allow_late_submission: z.boolean(),
  allowed_mime_types: z.array(z.string()),
  max_file_size_mb: z.number().int(),
  max_files_per_submission: z.number().int(),
  allow_resubmission: z.boolean(),
  max_resubmissions: z.number().int(),
  auto_scan: z.boolean(),
  require_ai_disclosure: z.boolean().optional().default(false),
  ai_flag_threshold: z.number().int(),
  similarity_flag_threshold: z.number().int(),
  appeal_window_days: z.number().int(),
  color: CampaignColorSchema,
  version: z.number().int().positive(),
  etag: z.string(),
  created_by: z.string().min(1),
  created_at: z.string(),
  updated_at: z.string(),
});

export const PaginatedCampaignsSchema = z.object({
  items: z.array(CampaignOutSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
});

export const CampaignStatsSummarySchema = z.object({
  total_documents: z.number().int().nonnegative(),
  submitted_count: z.number().int().nonnegative(),
  flagged_count: z.number().int().nonnegative(),
  reviewed_count: z.number().int().nonnegative(),
});

export const CalendarEventOutSchema = z.object({
  id: z.string().min(1),
  workspace_id: z.string().min(1),
  workspace_name: z.string(),
  title: z.string(),
  status: CampaignStatusSchema,
  color: CampaignColorSchema,
  start_at: z.string(),
  deadline: z.string(),
  end_at: z.string(),
  allow_late_submission: z.boolean(),
  version: z.number().int().positive(),
  etag: z.string(),
  can_edit_schedule: z.boolean(),
  stats: CampaignStatsSummarySchema,
});

export const CalendarEventsResponseSchema = z.object({
  items: z.array(CalendarEventOutSchema),
  start: z.string(),
  end: z.string(),
  timezone: z.string(),
  total: z.number().int().nonnegative(),
});

export type ErrorResponse = z.infer<typeof ErrorResponseSchema>;
export type UserPublic = z.infer<typeof UserPublicSchema>;
export type RegisterResponse = z.infer<typeof RegisterResponseSchema>;
export type AuthTokenResponse = z.infer<typeof AuthTokenResponseSchema>;
export type FileCategory = z.infer<typeof FileCategorySchema>;
export type FileStatus = z.infer<typeof FileStatusSchema>;
export type AiDisclosureLevel = z.infer<typeof AiDisclosureLevelSchema>;
export type DisclosureAlignmentStatus = z.infer<typeof DisclosureAlignmentStatusSchema>;
export type AiDisclosureComparison = z.infer<typeof AiDisclosureComparisonSchema>;
export type FalsePositiveRiskLevel = z.infer<typeof FalsePositiveRiskLevelSchema>;
export type FalsePositiveFactor = z.infer<typeof FalsePositiveFactorSchema>;
export type FalsePositiveGuard = z.infer<typeof FalsePositiveGuardSchema>;
export type PresignUploadResponse = z.infer<typeof PresignUploadResponseSchema>;
export type FileOut = z.infer<typeof FileOutSchema>;
export type FileDownloadUrlResponse = z.infer<typeof FileDownloadUrlResponseSchema>;
export type PaginatedFiles = z.infer<typeof PaginatedFilesSchema>;
export type AnalysisStatus = z.infer<typeof AnalysisStatusSchema>;
export type VerdictLevel = z.infer<typeof VerdictLevelSchema>;
export type SignalOut = z.infer<typeof SignalOutSchema>;
export type RemediationStep = z.infer<typeof RemediationStepSchema>;
export type SuspiciousSpan = z.infer<typeof SuspiciousSpanSchema>;
export type DerivedArtifact = z.infer<typeof DerivedArtifactSchema>;
export type AnalysisResult = z.infer<typeof AnalysisResultSchema>;
export type AnalysisListItem = z.infer<typeof AnalysisListItemSchema>;
export type PaginatedAnalyses = z.infer<typeof PaginatedAnalysesSchema>;
export type ChatSessionOut = z.infer<typeof ChatSessionOutSchema>;
export type ChatMessageOut = z.infer<typeof ChatMessageOutSchema>;
export type ChatSessionDetail = z.infer<typeof ChatSessionDetailSchema>;
export type SseDoneEvent = z.infer<typeof SseDoneEventSchema>;
export type SseErrorEvent = z.infer<typeof SseErrorEventSchema>;
export type AcceptedMessageResponse = z.infer<typeof AcceptedMessageResponseSchema>;
export type ProfileOut = z.infer<typeof ProfileOutSchema>;
export type AvatarInitResponse = z.infer<typeof AvatarInitResponseSchema>;
export type LoginEventOut = z.infer<typeof LoginEventOutSchema>;
export type PaginatedLoginActivity = z.infer<typeof PaginatedLoginActivitySchema>;
export type DailyLoginBucket = z.infer<typeof DailyLoginBucketSchema>;
export type DeviceStat = z.infer<typeof DeviceStatSchema>;
export type LoginStatsOut = z.infer<typeof LoginStatsOutSchema>;
export type ActiveSessionOut = z.infer<typeof ActiveSessionOutSchema>;
export type ActiveSessionsResponse = z.infer<typeof ActiveSessionsResponseSchema>;
export type OAuthProviderName = z.infer<typeof OAuthProviderSchema>;
export type OAuthIdentityOut = z.infer<typeof OAuthIdentityOutSchema>;
export type LinkedOAuthAccountsResponse = z.infer<typeof LinkedOAuthAccountsResponseSchema>;
export type OAuthLinkStartResponse = z.infer<typeof OAuthLinkStartResponseSchema>;
export type WorkspaceType = z.infer<typeof WorkspaceTypeSchema>;
export type InviteType = z.infer<typeof InviteTypeSchema>;
export type WorkspaceSummary = z.infer<typeof WorkspaceSummarySchema>;
export type WorkspaceListResponse = z.infer<typeof WorkspaceListResponseSchema>;
export type WorkspaceCoverInitResponse = z.infer<typeof WorkspaceCoverInitResponseSchema>;
export type WorkspaceMemberOut = z.infer<typeof WorkspaceMemberOutSchema>;
export type PaginatedWorkspaceMembers = z.infer<typeof PaginatedWorkspaceMembersSchema>;
export type WorkspaceInviteOut = z.infer<typeof WorkspaceInviteOutSchema>;
export type WorkspaceInviteListResponse = z.infer<typeof WorkspaceInviteListResponseSchema>;
export type AcceptInviteResponse = z.infer<typeof AcceptInviteResponseSchema>;
export type CampaignStatus = z.infer<typeof CampaignStatusSchema>;
export type CampaignColor = z.infer<typeof CampaignColorSchema>;
export type CampaignOut = z.infer<typeof CampaignOutSchema>;
export type PaginatedCampaigns = z.infer<typeof PaginatedCampaignsSchema>;
export type CampaignStatsSummary = z.infer<typeof CampaignStatsSummarySchema>;
export type CalendarEventOut = z.infer<typeof CalendarEventOutSchema>;
export type CalendarEventsResponse = z.infer<typeof CalendarEventsResponseSchema>;
