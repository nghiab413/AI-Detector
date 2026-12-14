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

export const UserPublicSchema = z.object({
  id: z.string().min(1),
  email: z.string().email(),
  role: z.enum(["user", "admin"]),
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
export const SignalAxisSchema = z.enum(["ai", "manipulation", "both"]);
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

export const AnalysisResultSchema = z.object({
  id: z.string().min(1),
  file_id: z.string().min(1),
  status: AnalysisStatusSchema,
  progress: z.number().int().min(0).max(100),
  algorithm_version: z.string(),
  ai_probability: z.number().min(0).max(100).nullable(),
  manipulation_probability: z.number().min(0).max(100).nullable(),
  confidence: z.number().min(0).max(100).nullable(),
  verdict_level: VerdictLevelSchema.nullable(),
  disclaimer: z.string(),
  signals: z.array(SignalOutSchema).default([]),
  explanation: z.string().nullable(),
  remediation: z.array(RemediationStepSchema).default([]),
  limitations: z.array(z.string()).default([]),
  suspicious_spans: z.array(SuspiciousSpanSchema).default([]),
  artifacts: z.array(DerivedArtifactSchema).default([]),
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
  manipulation_probability: z.number().min(0).max(100).nullable(),
  confidence: z.number().min(0).max(100).nullable(),
  verdict_level: VerdictLevelSchema.nullable(),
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

export const AdminCategoryCountSchema = z.object({
  category: z.enum(["image", "pdf", "docx"]),
  count: z.number().int().nonnegative(),
});

export const AdminTimePointSchema = z.object({
  date: z.string(),
  count: z.number().int().nonnegative(),
  image_count: z.number().int().nonnegative(),
  pdf_count: z.number().int().nonnegative(),
  docx_count: z.number().int().nonnegative(),
});

export const AdminDashboardSummarySchema = z.object({
  total_checks: z.number().int().nonnegative(),
  checks_by_category: z.array(AdminCategoryCountSchema),
  total_accounts: z.number().int().nonnegative(),
  new_accounts_7_days: z.number().int().nonnegative(),
  checks_over_time: z.array(AdminTimePointSchema),
});

export const AdminAccountOutSchema = z.object({
  id: z.string().min(1),
  email: z.string().email(),
  role: z.enum(["user", "admin"]),
  is_active: z.boolean(),
  created_at: z.string(),
  analysis_count: z.number().int().nonnegative(),
});

export const PaginatedAdminAccountsSchema = z.object({
  items: z.array(AdminAccountOutSchema),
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

export type ErrorResponse = z.infer<typeof ErrorResponseSchema>;
export type UserPublic = z.infer<typeof UserPublicSchema>;
export type RegisterResponse = z.infer<typeof RegisterResponseSchema>;
export type AuthTokenResponse = z.infer<typeof AuthTokenResponseSchema>;
export type FileCategory = z.infer<typeof FileCategorySchema>;
export type FileStatus = z.infer<typeof FileStatusSchema>;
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
export type AdminDashboardSummary = z.infer<typeof AdminDashboardSummarySchema>;
export type AdminAccountOut = z.infer<typeof AdminAccountOutSchema>;
export type PaginatedAdminAccounts = z.infer<typeof PaginatedAdminAccountsSchema>;
export type ChatSessionOut = z.infer<typeof ChatSessionOutSchema>;
export type ChatMessageOut = z.infer<typeof ChatMessageOutSchema>;
export type ChatSessionDetail = z.infer<typeof ChatSessionDetailSchema>;
export type SseDoneEvent = z.infer<typeof SseDoneEventSchema>;
export type SseErrorEvent = z.infer<typeof SseErrorEventSchema>;
