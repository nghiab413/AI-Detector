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
  quote: z.string().nullable().optional(),
  score: z.number().min(0).max(1).nullable().optional(),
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

export const ExifTreeSchema = z.object({
  camera: z.record(z.string(), z.string()).default({}),
  lens: z.record(z.string(), z.string()).default({}),
  timestamps: z.record(z.string(), z.string()).default({}),
  software_and_ai: z.record(z.string(), z.string()).default({}),
  color_and_image: z.record(z.string(), z.string()).default({}),
  sensitive: z.record(z.string(), z.string()).default({}),
  sensitive_redacted: z.boolean().default(false),
  has_exif: z.boolean().default(false),
  has_xmp: z.boolean().default(false),
});

export const AnalysisResultSchema = z.object({
  id: z.string().min(1),
  file_id: z.string().min(1).nullable().optional(),
  document_id: z.string().min(1).nullable().optional(),
  document_version_id: z.string().min(1).nullable().optional(),
  workspace_id: z.string().min(1).nullable().optional(),
  campaign_id: z.string().min(1).nullable().optional(),
  campaign_title: z.string().nullable().optional(),
  ai_flag_threshold: z.number().min(0).max(100).nullable().optional(),
  media_kind: z.enum(["image", "document"]).nullable().optional(),
  original_filename: z.string().nullable().optional(),
  run_no: z.number().int().min(1).default(1),
  status: AnalysisStatusSchema,
  progress: z.number().int().min(0).max(100),
  algorithm_version: z.string(),
  model_used: z.string().nullable().optional(),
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
  exif_tree: ExifTreeSchema.nullable().optional(),
  extracted_doc_meta: z.record(z.string(), z.unknown()).default({}),
  error_code: z.string().nullable(),
  created_at: z.string(),
  completed_at: z.string().nullable(),
});

export const AnalysisListItemSchema = z.object({
  id: z.string().min(1),
  file_id: z.string().min(1).nullable().optional(),
  document_id: z.string().min(1).nullable().optional(),
  document_version_id: z.string().min(1).nullable().optional(),
  run_no: z.number().int().min(1).default(1),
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

export const VersionAnalysisHistoryOutSchema = z.object({
  document_id: z.string().min(1),
  document_version_id: z.string().min(1),
  items: z.array(AnalysisResultSchema),
  total: z.number().int().nonnegative(),
});

export const RerunAnalysisOutSchema = z.object({
  analysis_id: z.string().min(1),
  job_id: z.string().min(1),
  run_no: z.number().int().min(1),
  status: AnalysisStatusSchema,
  document_id: z.string().min(1),
  document_version_id: z.string().min(1),
});

export const CampaignBatchRerunOutSchema = z.object({
  campaign_id: z.string().min(1),
  queued_count: z.number().int().nonnegative(),
  skipped_count: z.number().int().nonnegative(),
  job_ids: z.array(z.string().min(1)).default([]),
});

export const RevisionSuggestionOutSchema = z.object({
  id: z.string().min(1),
  analysis_id: z.string().min(1),
  span_index: z.number().int().nullable().optional(),
  span_start: z.number().int().nullable().optional(),
  span_end: z.number().int().nullable().optional(),
  span_quote: z.string().nullable().optional(),
  explanation: z.string(),
  suggestions: z.array(z.string()),
  self_check_questions: z.array(z.string()),
  is_fallback: z.boolean(),
  created_at: z.string(),
});

export const RevisionSuggestionListOutSchema = z.object({
  analysis_id: z.string().min(1),
  disclaimer: z.string(),
  ethical_notice: z.string(),
  items: z.array(RevisionSuggestionOutSchema),
});

export const VersionCompareSummarySchema = z.object({
  version_id: z.string().min(1),
  version_no: z.number().int().min(1),
  analysis_id: z.string().min(1),
  run_no: z.number().int().min(1),
  ai_probability: z.number().min(0).max(100).nullable(),
  confidence: z.number().min(0).max(100).nullable(),
  verdict_level: VerdictLevelSchema.nullable(),
  suspicious_spans_count: z.number().int().nonnegative(),
  completed_at: z.string().nullable(),
});

export const SignalDiffItemSchema = z.object({
  signal_name: z.string(),
  display_name: z.string(),
  status_v1: SignalStatusSchema.nullable().optional(),
  score_v1: z.number().nullable().optional(),
  status_v2: SignalStatusSchema.nullable().optional(),
  score_v2: z.number().nullable().optional(),
  delta: z.number().nullable().optional(),
});

export const DiffLineOutSchema = z.object({
  kind: z.enum(["equal", "add", "remove"]),
  text: z.string(),
});

export const DocumentCompareOutSchema = z.object({
  document_id: z.string().min(1),
  document_title: z.string(),
  v1: VersionCompareSummarySchema,
  v2: VersionCompareSummarySchema,
  delta_ai: z.number(),
  similarity_v1: z.number().nullable().optional(),
  similarity_v2: z.number().nullable().optional(),
  delta_similarity: z.number().nullable().optional(),
  suspicious_spans_v1: z.number().int().nonnegative(),
  suspicious_spans_v2: z.number().int().nonnegative(),
  delta_spans: z.number().int(),
  resolved_quotes: z.array(z.string()).default([]),
  new_quotes: z.array(z.string()).default([]),
  signals_diff: z.array(SignalDiffItemSchema).default([]),
  diff_lines: z.array(DiffLineOutSchema).default([]),
  disclaimer: z.string(),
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
  blind_grading: z.boolean().optional().default(false),
  ai_flag_threshold: z.number().int(),
  similarity_flag_threshold: z.number().int(),
  similarity_exclude_quotes: z.boolean().default(false),
  similarity_exclude_references: z.boolean().default(false),
  similarity_author_visible: z.boolean().default(true),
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

/* --- Phase 7: Folders, Tags, Documents, Versions, Clipboard & Trash --- */

export const MediaKindSchema = z.enum(["image", "document"]);
export const SubmissionStatusSchema = z.enum([
  "submitted",
  "scanning",
  "pending_review",
  "flagged",
  "approved",
  "rejected",
  "appealed",
]);
export const VersionUploadStatusSchema = z.enum(["pending", "uploaded", "validated", "failed"]);
export const DocumentSortSchema = z.enum([
  "created_at_desc",
  "created_at_asc",
  "updated_at_desc",
  "title_asc",
  "title_desc",
  "size_desc",
  "size_asc",
]);
export const ClipboardActionSchema = z.enum(["copy", "move"]);

export const FolderOutSchema = z.object({
  id: z.string().min(1),
  workspace_id: z.string().min(1),
  parent_id: z.string().nullable(),
  name: z.string(),
  depth: z.number().int().nonnegative(),
  created_by: z.string().min(1),
  created_at: z.string(),
  updated_at: z.string(),
});

export const FolderListResponseSchema = z.object({
  items: z.array(FolderOutSchema),
});

export const TagOutSchema = z.object({
  id: z.string().min(1),
  workspace_id: z.string().min(1),
  name: z.string(),
  color: CampaignColorSchema,
  created_by: z.string().min(1),
  created_at: z.string(),
});

export const TagListResponseSchema = z.object({
  items: z.array(TagOutSchema),
});

export const DocumentUploadSlotOutSchema = z.object({
  document_id: z.string().min(1),
  version_id: z.string().min(1),
  version_no: z.number().int().positive(),
  title: z.string(),
  original_filename: z.string(),
  upload_url: z.string().min(1),
  method: z.literal("PUT"),
  headers: z.record(z.string(), z.string()),
  expires_at: z.string(),
});

export const DocumentUploadInitResponseSchema = z.object({
  items: z.array(DocumentUploadSlotOutSchema),
});

export const DocumentVersionOutSchema = z.object({
  id: z.string().min(1),
  document_id: z.string().min(1),
  version_no: z.number().int().positive(),
  original_filename: z.string(),
  mime_type: z.string(),
  media_kind: MediaKindSchema,
  size_bytes: z.number().int().nonnegative(),
  sha256: z.string().nullable(),
  word_count: z.number().int().nonnegative().nullable(),
  image_phash: z.string().nullable(),
  image_dhash: z.string().nullable(),
  upload_status: VersionUploadStatusSchema,
  validation_error: z.string().nullable(),
  ai_disclosure_level: AiDisclosureLevelSchema.nullable().optional(),
  ai_disclosure_tools: z.string().nullable().optional(),
  ai_disclosure_note: z.string().nullable().optional(),
  ai_disclosed_at: z.string().nullable().optional(),
  created_by: z.string().min(1),
  created_at: z.string(),
});

export const DocumentVersionListResponseSchema = z.object({
  items: z.array(DocumentVersionOutSchema),
});

export const DocumentVersionDownloadOutSchema = z.object({
  download_url: z.string().min(1),
  expires_at: z.string(),
});

export const DocumentOutSchema = z.object({
  id: z.string().min(1),
  workspace_id: z.string().min(1),
  campaign_id: z.string().nullable(),
  folder_id: z.string().nullable(),
  owner_id: z.string().min(1),
  owner_name: z.string().nullable(),
  title: z.string(),
  current_version_id: z.string().nullable(),
  current_version: DocumentVersionOutSchema.nullable(),
  submission_status: SubmissionStatusSchema,
  is_final: z.boolean(),
  is_late: z.boolean(),
  has_cross_author_duplicate: z
    .boolean()
    .nullable()
    .optional()
    .transform((v) => v ?? null),
  tags: z.array(TagOutSchema).default([]),
  deleted_at: z.string().nullable().optional().transform((v) => v ?? null),
  purge_after: z.string().nullable().optional().transform((v) => v ?? null),
  created_at: z.string(),
  updated_at: z.string(),
});

export const PaginatedDocumentsSchema = z.object({
  items: z.array(DocumentOutSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
});

export const ClipboardItemSnapshotSchema = z.object({
  document_id: z.string().min(1),
  previous_folder_id: z.string().nullable(),
  new_folder_id: z.string().nullable(),
});

export const ClipboardResultOutSchema = z.object({
  action: ClipboardActionSchema,
  affected_count: z.number().int().nonnegative(),
  items: z.array(DocumentOutSchema),
  snapshots: z.array(ClipboardItemSnapshotSchema).default([]),
});

export const TrashListResponseSchema = z.object({
  items: z.array(DocumentOutSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
  retention_days: z.number().int().positive(),
});

/* --- Phase 8: Jobs, Realtime SSE & Notifications --- */

export const JobQueueSchema = z.enum(["analysis", "default"]);
export const JobStatusSchema = z.enum(["queued", "running", "completed", "failed", "cancelled"]);

export const JobOutSchema = z.object({
  id: z.string().min(1),
  queue_name: JobQueueSchema,
  job_type: z.string(),
  workspace_id: z.string().nullable(),
  created_by: z.string().min(1),
  resource_type: z.string(),
  resource_id: z.string().nullable(),
  status: JobStatusSchema,
  progress: z.number().int().min(0).max(100),
  attempts: z.number().int().nonnegative(),
  max_attempts: z.number().int().positive(),
  dead_lettered: z.boolean(),
  cancel_requested: z.boolean(),
  error_code: z.string().nullable().optional().transform((v) => v ?? null),
  error_message: z.string().nullable().optional().transform((v) => v ?? null),
  payload_json: z.record(z.string(), z.unknown()).default({}),
  result_json: z.record(z.string(), z.unknown()).nullable().optional().transform((v) => v ?? null),
  next_retry_at: z.string().nullable().optional().transform((v) => v ?? null),
  started_at: z.string().nullable().optional().transform((v) => v ?? null),
  finished_at: z.string().nullable().optional().transform((v) => v ?? null),
  created_at: z.string(),
  updated_at: z.string(),
});

export const PaginatedJobsSchema = z.object({
  items: z.array(JobOutSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
});

export const JobActionResponseSchema = z.object({
  job: JobOutSchema,
  message: z.string(),
});

export const ManualScanTriggerOutSchema = z.object({
  job: JobOutSchema,
  document_id: z.string().min(1),
  version_id: z.string().min(1),
});

export const EmailModeSchema = z.enum(["immediate", "daily_digest", "off"]);

export const NotificationOutSchema = z.object({
  id: z.string().min(1),
  user_id: z.string().min(1),
  workspace_id: z.string().nullable(),
  event_type: z.string(),
  title: z.string(),
  body: z.string(),
  link_path: z.string().nullable(),
  metadata_json: z.record(z.string(), z.unknown()).default({}),
  read_at: z.string().nullable(),
  created_at: z.string(),
});

export const PaginatedNotificationsSchema = z.object({
  items: z.array(NotificationOutSchema),
  total: z.number().int().nonnegative(),
  unread_count: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
});

export const MarkNotificationReadOutSchema = z.object({
  notification: NotificationOutSchema,
  unread_count: z.number().int().nonnegative(),
});

export const ReadAllNotificationsOutSchema = z.object({
  updated_count: z.number().int().nonnegative(),
  unread_count: z.number().int().nonnegative(),
});

export const NotificationPrefsOutSchema = z.object({
  email_mode: EmailModeSchema,
  analysis_completed: z.boolean(),
  review_decided: z.boolean(),
  submission_flagged: z.boolean(),
  campaign_schedule: z.boolean(),
  invites: z.boolean(),
  large_document: z.boolean(),
  security_alerts: z.literal(true),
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
export type MediaKind = z.infer<typeof MediaKindSchema>;
export type SubmissionStatus = z.infer<typeof SubmissionStatusSchema>;
export type VersionUploadStatus = z.infer<typeof VersionUploadStatusSchema>;
export type DocumentSort = z.infer<typeof DocumentSortSchema>;
export type ClipboardAction = z.infer<typeof ClipboardActionSchema>;
export type FolderOut = z.infer<typeof FolderOutSchema>;
export type FolderListResponse = z.infer<typeof FolderListResponseSchema>;
export type TagOut = z.infer<typeof TagOutSchema>;
export type TagListResponse = z.infer<typeof TagListResponseSchema>;
export type DocumentUploadSlotOut = z.infer<typeof DocumentUploadSlotOutSchema>;
export type DocumentUploadInitResponse = z.infer<typeof DocumentUploadInitResponseSchema>;
export type DocumentVersionOut = z.infer<typeof DocumentVersionOutSchema>;
export type DocumentVersionListResponse = z.infer<typeof DocumentVersionListResponseSchema>;
export type DocumentVersionDownloadOut = z.infer<typeof DocumentVersionDownloadOutSchema>;
export type DocumentOut = z.infer<typeof DocumentOutSchema>;
export type PaginatedDocuments = z.infer<typeof PaginatedDocumentsSchema>;
export type ClipboardItemSnapshot = z.infer<typeof ClipboardItemSnapshotSchema>;
export type ClipboardResultOut = z.infer<typeof ClipboardResultOutSchema>;
export type TrashListResponse = z.infer<typeof TrashListResponseSchema>;
export type JobQueue = z.infer<typeof JobQueueSchema>;
export type JobStatus = z.infer<typeof JobStatusSchema>;
export type JobOut = z.infer<typeof JobOutSchema>;
export type PaginatedJobs = z.infer<typeof PaginatedJobsSchema>;
export type JobActionResponse = z.infer<typeof JobActionResponseSchema>;
export type ManualScanTriggerOut = z.infer<typeof ManualScanTriggerOutSchema>;
export type EmailMode = z.infer<typeof EmailModeSchema>;
export type NotificationOut = z.infer<typeof NotificationOutSchema>;
export type PaginatedNotifications = z.infer<typeof PaginatedNotificationsSchema>;
export type MarkNotificationReadOut = z.infer<typeof MarkNotificationReadOutSchema>;
export type ReadAllNotificationsOut = z.infer<typeof ReadAllNotificationsOutSchema>;
export type NotificationPrefsOut = z.infer<typeof NotificationPrefsOutSchema>;
export type ExifTree = z.infer<typeof ExifTreeSchema>;
export type VersionAnalysisHistoryOut = z.infer<typeof VersionAnalysisHistoryOutSchema>;
export type RerunAnalysisOut = z.infer<typeof RerunAnalysisOutSchema>;
export type CampaignBatchRerunOut = z.infer<typeof CampaignBatchRerunOutSchema>;
export type RevisionSuggestionOut = z.infer<typeof RevisionSuggestionOutSchema>;
export type RevisionSuggestionListOut = z.infer<typeof RevisionSuggestionListOutSchema>;
export type VersionCompareSummary = z.infer<typeof VersionCompareSummarySchema>;
export type SignalDiffItem = z.infer<typeof SignalDiffItemSchema>;
export type DiffLineOut = z.infer<typeof DiffLineOutSchema>;
export type DocumentCompareOut = z.infer<typeof DocumentCompareOutSchema>;

/* --- Phase 10: Similarity / Plagiarism & Reference Library --- */

export const SimilarityStatusSchema = z.enum(["queued", "running", "completed", "failed"]);
export const MatchedSourceTypeSchema = z.enum(["submission", "reference", "cross_workspace"]);
export const MatchTypeSchema = z.enum([
  "text_exact",
  "text_winnowing",
  "image_sha256",
  "image_perceptual",
]);

export const MatchedSpanOutSchema = z.object({
  source_start: z.number().int().nonnegative(),
  source_end: z.number().int().nonnegative(),
  target_start: z.number().int().nonnegative().nullable().optional(),
  target_end: z.number().int().nonnegative().nullable().optional(),
  snippet: z.string().default(""),
  target_snippet: z.string().nullable().optional(),
  word_count: z.number().int().nonnegative().default(0),
});

export const SimilarityMatchOutSchema = z.object({
  id: z.string().min(1),
  matched_source_type: MatchedSourceTypeSchema,
  matched_source_id: z.string().nullable().optional(),
  matched_document_id: z.string().nullable().optional(),
  is_masked: z.boolean().default(false),
  match_type: MatchTypeSchema,
  similarity_percent: z.number().min(0).max(100),
  hamming_distance: z.number().int().nullable().optional(),
  matched_word_count: z.number().int().nonnegative().default(0),
  display_label: z.string(),
  shared_tags: z.array(z.string()).default([]),
  metadata_overlap: z.array(z.string()).default([]),
  same_campaign: z.boolean().default(false),
  matched_spans: z.array(MatchedSpanOutSchema).default([]),
  accepted_citation: z.boolean().default(false),
  citation_note: z.string().nullable().optional(),
  reviewed_at: z.string().nullable().optional(),
});

export const SimilarityRunSummaryOutSchema = z.object({
  id: z.string().min(1),
  run_no: z.number().int().min(1),
  status: SimilarityStatusSchema,
  similarity_score: z.number().min(0).max(100).nullable(),
  effective_similarity_score: z.number().min(0).max(100).nullable().optional(),
  created_at: z.string(),
  completed_at: z.string().nullable().optional(),
});

export const SimilarityResultOutSchema = z.object({
  id: z.string().min(1),
  document_id: z.string().min(1),
  document_version_id: z.string().min(1),
  workspace_id: z.string().min(1),
  run_no: z.number().int().min(1),
  status: SimilarityStatusSchema,
  similarity_score: z.number().min(0).max(100).nullable(),
  effective_similarity_score: z.number().min(0).max(100).nullable().optional(),
  matched_word_count: z.number().int().nonnegative().default(0),
  total_word_count: z.number().int().nonnegative().default(0),
  campaign_similarity_flag_threshold: z.number().int().min(0).max(100).nullable().optional(),
  flagged_by_similarity: z.boolean().default(false),
  cross_workspace_included: z.boolean().default(false),
  exclude_quotes: z.boolean().default(false),
  exclude_references: z.boolean().default(false),
  author_visibility_restricted: z.boolean().default(false),
  self_version_count: z.number().int().nonnegative().default(0),
  algorithm_version: z.string().default("1.0"),
  disclaimer: z.string(),
  limitations: z.array(z.string()).default([]),
  document_text_preview: z.string().nullable().optional(),
  runs: z.array(SimilarityRunSummaryOutSchema).default([]),
  matches: z.array(SimilarityMatchOutSchema).default([]),
  error_code: z.string().nullable().optional(),
  started_at: z.string().nullable().optional(),
  completed_at: z.string().nullable().optional(),
  created_at: z.string(),
});

export const SimilarityRerunOutSchema = z.object({
  similarity_id: z.string().min(1),
  job_id: z.string().nullable().optional(),
  document_id: z.string().min(1),
  document_version_id: z.string().min(1),
  run_no: z.number().int().min(1),
  status: SimilarityStatusSchema,
  deduped: z.boolean().default(false),
});

export const CitationDecisionOutSchema = z.object({
  match_id: z.string().min(1),
  similarity_result_id: z.string().min(1),
  accepted_citation: z.boolean(),
  citation_note: z.string().nullable().optional(),
  effective_similarity_score: z.number().min(0).max(100).nullable().optional(),
  reviewed_at: z.string().nullable().optional(),
});

export const SimilaritySourcePreviewOutSchema = z.object({
  match_id: z.string().min(1),
  matched_source_type: z.enum(["submission", "reference"]),
  title: z.string(),
  source_label: z.string().nullable().optional(),
  source_text: z.string(),
  target_text: z.string(),
  matched_spans: z.array(MatchedSpanOutSchema).default([]),
});

export const ReferenceDocumentOutSchema = z.object({
  id: z.string().min(1),
  workspace_id: z.string().min(1),
  title: z.string(),
  source_label: z.string().nullable().optional(),
  is_template_exclusion: z.boolean().optional().default(false),
  original_filename: z.string(),
  mime_type: z.string(),
  media_kind: z.enum(["image", "document"]),
  size_bytes: z.number().int().positive(),
  sha256: z.string().nullable().optional(),
  word_count: z.number().int().nullable().optional(),
  status: z.enum(["pending", "indexed", "failed"]),
  error_code: z.string().nullable().optional(),
  uploaded_by: z.string().min(1),
  created_at: z.string(),
});

export const ReferenceUploadInitOutSchema = z.object({
  reference_id: z.string().min(1),
  workspace_id: z.string().min(1),
  upload_url: z.string().min(1),
  headers: z.record(z.string(), z.string()).default({}),
  expires_in: z.number().int().positive(),
  status: z.enum(["pending", "indexed", "failed"]),
});

export const PaginatedReferencesOutSchema = z.object({
  items: z.array(ReferenceDocumentOutSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
});

export type MatchedSpanOut = z.infer<typeof MatchedSpanOutSchema>;
export type SimilarityMatchOut = z.infer<typeof SimilarityMatchOutSchema>;
export type SimilarityResultOut = z.infer<typeof SimilarityResultOutSchema>;
export type SimilarityRerunOut = z.infer<typeof SimilarityRerunOutSchema>;
export type CitationDecisionOut = z.infer<typeof CitationDecisionOutSchema>;
export type SimilaritySourcePreviewOut = z.infer<typeof SimilaritySourcePreviewOutSchema>;
export type ReferenceDocumentOut = z.infer<typeof ReferenceDocumentOutSchema>;
export type ReferenceUploadInitOut = z.infer<typeof ReferenceUploadInitOutSchema>;
export type PaginatedReferencesOut = z.infer<typeof PaginatedReferencesOutSchema>;
