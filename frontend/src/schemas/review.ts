/**
 * Zod runtime schemas for Phase 11 Review Queue, Positioned Annotations, Templates & Appeals.
 */

import { z } from "zod";
import { MediaKindSchema, SubmissionStatusSchema } from "./api";

export const ReviewDecisionSchema = z.enum(["approved", "rejected"]);
export type ReviewDecision = z.infer<typeof ReviewDecisionSchema>;

export const NoteVisibilitySchema = z.enum(["internal", "author_visible"]);
export type NoteVisibility = z.infer<typeof NoteVisibilitySchema>;

export const NoteAnchorTypeSchema = z.enum(["general", "text_offset", "image_bbox"]);
export type NoteAnchorType = z.infer<typeof NoteAnchorTypeSchema>;

export const AppealStatusSchema = z.enum(["open", "upheld", "overturned"]);
export type AppealStatus = z.infer<typeof AppealStatusSchema>;

export const AppealResolutionSchema = z.enum(["upheld", "overturned"]);
export type AppealResolution = z.infer<typeof AppealResolutionSchema>;

export const AttachmentUploadStatusSchema = z.enum(["pending", "validated", "failed"]);
export type AttachmentUploadStatus = z.infer<typeof AttachmentUploadStatusSchema>;

export const ReviewQueueSortSchema = z.enum([
  "priority",
  "ai_desc",
  "similarity_desc",
  "created_desc",
  "created_asc",
]);
export type ReviewQueueSort = z.infer<typeof ReviewQueueSortSchema>;

export const TextOffsetAnchorSchema = z.object({
  start: z.number().int().min(0),
  end: z.number().int().min(1),
  quote: z.string().nullable().optional(),
});
export type TextOffsetAnchor = z.infer<typeof TextOffsetAnchorSchema>;

export const ImageBboxAnchorSchema = z.object({
  x: z.number().min(0).max(1),
  y: z.number().min(0).max(1),
  w: z.number().min(0.01).max(1),
  h: z.number().min(0.01).max(1),
});
export type ImageBboxAnchor = z.infer<typeof ImageBboxAnchorSchema>;

export const ReviewLockOutSchema = z.object({
  document_id: z.string(),
  locked_by: z.string().nullable().optional(),
  locked_by_name: z.string().nullable().optional(),
  locked_until: z.string().nullable().optional(),
  is_locked_by_me: z.boolean().default(false),
  is_active: z.boolean().default(false),
});
export type ReviewLockOut = z.infer<typeof ReviewLockOutSchema>;

export const ReviewOutSchema = z.object({
  id: z.string(),
  document_id: z.string(),
  document_version_id: z.string().nullable().optional(),
  workspace_id: z.string(),
  reviewer_id: z.string(),
  reviewer_name: z.string().nullable().optional(),
  decision: ReviewDecisionSchema,
  previous_status: SubmissionStatusSchema,
  resulting_status: SubmissionStatusSchema,
  reason: z.string().nullable().optional(),
  is_admin_override: z.boolean().default(false),
  created_at: z.string(),
});
export type ReviewOut = z.infer<typeof ReviewOutSchema>;

export const ReviewQueueCountsSchema = z.object({
  flagged: z.number().int().min(0),
  appealed: z.number().int().min(0),
  pending_review: z.number().int().min(0),
  approved: z.number().int().min(0),
  rejected: z.number().int().min(0),
  total: z.number().int().min(0),
});
export type ReviewQueueCounts = z.infer<typeof ReviewQueueCountsSchema>;

export const ReviewQueueItemSchema = z.object({
  document_id: z.string(),
  workspace_id: z.string(),
  campaign_id: z.string().nullable().optional(),
  campaign_title: z.string().nullable().optional(),
  title: z.string(),
  owner_id: z.string().nullable().optional(),
  owner_name: z.string().nullable().optional(),
  blind_grading_active: z.boolean().optional().default(false),
  current_version_id: z.string().nullable().optional(),
  media_kind: MediaKindSchema.nullable().optional(),
  submission_status: SubmissionStatusSchema,
  is_final: z.boolean(),
  is_late: z.boolean(),
  has_cross_author_duplicate: z.boolean(),
  ai_probability: z.number().nullable().optional(),
  similarity_score: z.number().nullable().optional(),
  assigned_reviewer_id: z.string().nullable().optional(),
  assigned_reviewer_name: z.string().nullable().optional(),
  review_lock: ReviewLockOutSchema,
  open_appeal_id: z.string().nullable().optional(),
  notes_count: z.number().int().min(0).default(0),
  created_at: z.string(),
  updated_at: z.string(),
});
export type ReviewQueueItem = z.infer<typeof ReviewQueueItemSchema>;

export const ReviewQueueResponseSchema = z.object({
  items: z.array(ReviewQueueItemSchema),
  counts: ReviewQueueCountsSchema,
  total: z.number().int().min(0),
  limit: z.number().int().min(1),
  offset: z.number().int().min(0),
});
export type ReviewQueueResponse = z.infer<typeof ReviewQueueResponseSchema>;

export const BulkReviewResponseSchema = z.object({
  action: z.enum(["assign", "approve_unflagged"]),
  succeeded_ids: z.array(z.string()),
  skipped: z.array(
    z.object({
      document_id: z.string(),
      reason_code: z.string(),
    }),
  ),
});
export type BulkReviewResponse = z.infer<typeof BulkReviewResponseSchema>;

export const ReviewNoteRevisionSchema = z.object({
  id: z.string(),
  note_id: z.string(),
  actor_id: z.string(),
  actor_name: z.string().nullable().optional(),
  action: z.enum(["edited", "deleted"]),
  previous_body: z.string(),
  new_body: z.string().nullable().optional(),
  created_at: z.string(),
});
export type ReviewNoteRevision = z.infer<typeof ReviewNoteRevisionSchema>;

export const ReviewNoteOutSchema = z.object({
  id: z.string(),
  document_id: z.string(),
  document_version_id: z.string().nullable().optional(),
  workspace_id: z.string(),
  author_id: z.string(),
  author_name: z.string().nullable().optional(),
  author_role: z.string().nullable().optional(),
  visibility: NoteVisibilitySchema,
  anchor_type: NoteAnchorTypeSchema,
  anchor_json: z.record(z.string(), z.unknown()).nullable().optional(),
  body: z.string(),
  is_edited: z.boolean(),
  edited_at: z.string().nullable().optional(),
  deleted_at: z.string().nullable().optional(),
  created_at: z.string(),
  revisions: z.array(ReviewNoteRevisionSchema).default([]),
});
export type ReviewNoteOut = z.infer<typeof ReviewNoteOutSchema>;

export const ReviewNoteListResponseSchema = z.object({
  items: z.array(ReviewNoteOutSchema),
  total: z.number().int().min(0),
});
export type ReviewNoteListResponse = z.infer<typeof ReviewNoteListResponseSchema>;

export const ReviewNoteTemplateOutSchema = z.object({
  id: z.string(),
  workspace_id: z.string(),
  title: z.string(),
  body: z.string(),
  default_visibility: NoteVisibilitySchema,
  is_builtin: z.boolean().default(false),
  created_by: z.string().nullable().optional(),
  created_at: z.string().nullable().optional(),
});
export type ReviewNoteTemplateOut = z.infer<typeof ReviewNoteTemplateOutSchema>;

export const ReviewNoteTemplateListResponseSchema = z.object({
  items: z.array(ReviewNoteTemplateOutSchema),
});
export type ReviewNoteTemplateListResponse = z.infer<typeof ReviewNoteTemplateListResponseSchema>;

export const AppealAttachmentOutSchema = z.object({
  id: z.string(),
  appeal_id: z.string(),
  original_filename: z.string(),
  mime_type: z.string(),
  size_bytes: z.number().int().min(1),
  sha256: z.string().nullable().optional(),
  upload_status: AttachmentUploadStatusSchema,
  validation_error: z.string().nullable().optional(),
  created_at: z.string(),
});
export type AppealAttachmentOut = z.infer<typeof AppealAttachmentOutSchema>;

export const AppealAttachmentPresignResponseSchema = z.object({
  attachment: AppealAttachmentOutSchema,
  upload_url: z.string(),
  method: z.literal("PUT"),
  headers: z.record(z.string(), z.string()),
  expires_at: z.string(),
});
export type AppealAttachmentPresignResponse = z.infer<typeof AppealAttachmentPresignResponseSchema>;

export const AppealAttachmentDownloadResponseSchema = z.object({
  attachment_id: z.string(),
  download_url: z.string(),
  expires_at: z.string(),
});
export type AppealAttachmentDownloadResponse = z.infer<
  typeof AppealAttachmentDownloadResponseSchema
>;

export const AppealOutSchema = z.object({
  id: z.string(),
  document_id: z.string(),
  workspace_id: z.string(),
  review_id: z.string(),
  author_id: z.string(),
  author_name: z.string().nullable().optional(),
  reason: z.string(),
  status: AppealStatusSchema,
  resolved_by: z.string().nullable().optional(),
  resolved_by_name: z.string().nullable().optional(),
  resolution_note: z.string().nullable().optional(),
  resolved_at: z.string().nullable().optional(),
  created_at: z.string(),
  attachments: z.array(AppealAttachmentOutSchema).default([]),
});
export type AppealOut = z.infer<typeof AppealOutSchema>;

export const DocumentReviewSummaryOutSchema = z.object({
  document_id: z.string(),
  workspace_id: z.string(),
  campaign_id: z.string().nullable().optional(),
  title: z.string(),
  submission_status: SubmissionStatusSchema,
  is_final: z.boolean(),
  is_late: z.boolean(),
  assigned_reviewer_id: z.string().nullable().optional(),
  assigned_reviewer_name: z.string().nullable().optional(),
  review_lock: ReviewLockOutSchema.nullable().optional(),
  can_appeal: z.boolean(),
  appeal_disabled_reason: z.string().nullable().optional(),
  appeal_deadline: z.string().nullable().optional(),
  appeal_window_days: z.number().int().min(0),
  reviews: z.array(ReviewOutSchema).default([]),
  appeals: z.array(AppealOutSchema).default([]),
});
export type DocumentReviewSummaryOut = z.infer<typeof DocumentReviewSummaryOutSchema>;
