/**
 * Typed HTTP client for Phase 11 Review Queue, Positioned Annotations, Templates & Appeals.
 * Every response is runtime-validated against Zod schemas in `../schemas/review`.
 */

import type { AllowedMimeType } from "./uploadClient";
import type { SubmissionStatus } from "../schemas/api";
import {
  type AppealAttachmentDownloadResponse,
  AppealAttachmentDownloadResponseSchema,
  type AppealAttachmentOut,
  AppealAttachmentOutSchema,
  type AppealAttachmentPresignResponse,
  AppealAttachmentPresignResponseSchema,
  type AppealOut,
  AppealOutSchema,
  type AppealResolution,
  type BulkReviewResponse,
  BulkReviewResponseSchema,
  type DocumentReviewSummaryOut,
  DocumentReviewSummaryOutSchema,
  type ImageBboxAnchor,
  type NoteAnchorType,
  type NoteVisibility,
  type ReviewDecision,
  type ReviewLockOut,
  ReviewLockOutSchema,
  type ReviewNoteListResponse,
  ReviewNoteListResponseSchema,
  type ReviewNoteOut,
  ReviewNoteOutSchema,
  type ReviewNoteTemplateListResponse,
  ReviewNoteTemplateListResponseSchema,
  type ReviewNoteTemplateOut,
  ReviewNoteTemplateOutSchema,
  type ReviewOut,
  ReviewOutSchema,
  type ReviewQueueResponse,
  ReviewQueueResponseSchema,
  type ReviewQueueSort,
  type TextOffsetAnchor,
} from "../schemas/review";
import { apiRequest } from "./apiClient";

export interface ReviewQueueParams {
  status?: SubmissionStatus;
  campaignId?: string;
  assignedTo?: string;
  unassignedOnly?: boolean;
  minAi?: number;
  minSimilarity?: number;
  isLate?: boolean;
  q?: string;
  sort?: ReviewQueueSort;
  limit?: number;
  offset?: number;
}

export async function listReviewQueue(
  workspaceId: string,
  params: ReviewQueueParams = {},
): Promise<ReviewQueueResponse> {
  const qs = new URLSearchParams();
  if (params.status) qs.set("status", params.status);
  if (params.campaignId) qs.set("campaign_id", params.campaignId);
  if (params.assignedTo) qs.set("assigned_to", params.assignedTo);
  if (params.unassignedOnly) qs.set("unassigned_only", "true");
  if (typeof params.minAi === "number" && !Number.isNaN(params.minAi)) {
    qs.set("min_ai", String(params.minAi));
  }
  if (typeof params.minSimilarity === "number" && !Number.isNaN(params.minSimilarity)) {
    qs.set("min_similarity", String(params.minSimilarity));
  }
  if (typeof params.isLate === "boolean") qs.set("is_late", String(params.isLate));
  if (params.q && params.q.trim()) qs.set("q", params.q.trim());
  if (params.sort) qs.set("sort", params.sort);
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/review-queue${suffix}`,
    { method: "GET" },
    ReviewQueueResponseSchema,
  );
}

export async function bulkReviewQueueAction(
  workspaceId: string,
  payload: {
    action: "assign" | "approve_unflagged";
    document_ids: string[];
    assigned_reviewer_id?: string | null;
    reason?: string | null;
  },
): Promise<BulkReviewResponse> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/review-queue/bulk`,
    { method: "POST", body: payload },
    BulkReviewResponseSchema,
  );
}

export async function getDocumentReviewSummary(
  documentId: string,
): Promise<DocumentReviewSummaryOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(documentId)}/reviews`,
    { method: "GET" },
    DocumentReviewSummaryOutSchema,
  );
}

export async function submitReviewDecision(
  documentId: string,
  payload: {
    decision: ReviewDecision;
    reason?: string | null;
    force_takeover?: boolean;
  },
): Promise<ReviewOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(documentId)}/reviews`,
    { method: "POST", body: payload },
    ReviewOutSchema,
  );
}

export async function assignDocumentReviewer(
  documentId: string,
  assignedReviewerId: string | null,
): Promise<DocumentReviewSummaryOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(documentId)}/assignee`,
    { method: "PATCH", body: { assigned_reviewer_id: assignedReviewerId } },
    DocumentReviewSummaryOutSchema,
  );
}

export async function acquireReviewLock(documentId: string): Promise<ReviewLockOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(documentId)}/review-lock`,
    { method: "POST" },
    ReviewLockOutSchema,
  );
}

export async function releaseReviewLock(documentId: string): Promise<ReviewLockOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(documentId)}/review-lock`,
    { method: "DELETE" },
    ReviewLockOutSchema,
  );
}

export async function listDocumentNotes(documentId: string): Promise<ReviewNoteListResponse> {
  return apiRequest(
    `/documents/${encodeURIComponent(documentId)}/notes`,
    { method: "GET" },
    ReviewNoteListResponseSchema,
  );
}

export async function createDocumentNote(
  documentId: string,
  payload: {
    document_version_id?: string | null;
    visibility: NoteVisibility;
    anchor_type: NoteAnchorType;
    text_anchor?: TextOffsetAnchor | null;
    image_anchor?: ImageBboxAnchor | null;
    body: string;
  },
): Promise<ReviewNoteOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(documentId)}/notes`,
    { method: "POST", body: payload },
    ReviewNoteOutSchema,
  );
}

export async function updateReviewNote(noteId: string, body: string): Promise<ReviewNoteOut> {
  return apiRequest(
    `/notes/${encodeURIComponent(noteId)}`,
    { method: "PATCH", body: { body } },
    ReviewNoteOutSchema,
  );
}

export async function deleteReviewNote(noteId: string): Promise<void> {
  await apiRequest(`/notes/${encodeURIComponent(noteId)}`, { method: "DELETE" }, null);
}

export async function listReviewTemplates(
  workspaceId: string,
): Promise<ReviewNoteTemplateListResponse> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/review-templates`,
    { method: "GET" },
    ReviewNoteTemplateListResponseSchema,
  );
}

export async function createReviewTemplate(
  workspaceId: string,
  payload: {
    title: string;
    body: string;
    default_visibility: NoteVisibility;
  },
): Promise<ReviewNoteTemplateOut> {
  return apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/review-templates`,
    { method: "POST", body: payload },
    ReviewNoteTemplateOutSchema,
  );
}

export async function deleteReviewTemplate(
  workspaceId: string,
  templateId: string,
): Promise<void> {
  await apiRequest(
    `/workspaces/${encodeURIComponent(workspaceId)}/review-templates/${encodeURIComponent(templateId)}`,
    { method: "DELETE" },
    null,
  );
}

export async function createDocumentAppeal(
  documentId: string,
  reason: string,
): Promise<AppealOut> {
  return apiRequest(
    `/documents/${encodeURIComponent(documentId)}/appeals`,
    { method: "POST", body: { reason } },
    AppealOutSchema,
  );
}

export async function presignAppealAttachment(
  appealId: string,
  payload: {
    filename: string;
    content_type: AllowedMimeType;
    size_bytes: number;
  },
): Promise<AppealAttachmentPresignResponse> {
  return apiRequest(
    `/appeals/${encodeURIComponent(appealId)}/attachments/presign`,
    { method: "POST", body: payload },
    AppealAttachmentPresignResponseSchema,
  );
}

export async function completeAppealAttachment(
  appealId: string,
  attachmentId: string,
): Promise<AppealAttachmentOut> {
  return apiRequest(
    `/appeals/${encodeURIComponent(appealId)}/attachments/${encodeURIComponent(attachmentId)}/complete`,
    { method: "POST" },
    AppealAttachmentOutSchema,
  );
}

export async function getAppealAttachmentDownloadUrl(
  appealId: string,
  attachmentId: string,
): Promise<AppealAttachmentDownloadResponse> {
  return apiRequest(
    `/appeals/${encodeURIComponent(appealId)}/attachments/${encodeURIComponent(attachmentId)}/download`,
    { method: "GET" },
    AppealAttachmentDownloadResponseSchema,
  );
}

export async function resolveAppeal(
  appealId: string,
  payload: {
    decision: AppealResolution;
    resolution_note: string;
  },
): Promise<AppealOut> {
  return apiRequest(
    `/appeals/${encodeURIComponent(appealId)}/resolve`,
    { method: "POST", body: payload },
    AppealOutSchema,
  );
}

export async function adminOverrideSubmission(
  documentId: string,
  payload: {
    target_status: "approved" | "rejected" | "pending_review";
    is_final: boolean;
    reason: string;
  },
): Promise<DocumentReviewSummaryOut> {
  return apiRequest(
    `/admin/documents/${encodeURIComponent(documentId)}/override`,
    { method: "POST", body: payload },
    DocumentReviewSummaryOutSchema,
  );
}
