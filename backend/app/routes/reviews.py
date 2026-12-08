"""Layer 1: FastAPI routes for Phase 11 Review Queue, Annotations, Templates & Appeals."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.controllers.deps import (
    AccessScope,
    Permission,
    RequestContext,
    get_request_context,
    get_review_controller,
    require,
)
from app.controllers.review_controller import ReviewController
from app.schemas.document import SubmissionStatusLiteral
from app.schemas.review import (
    AdminSubmissionOverrideRequest,
    AppealAttachmentDownloadResponse,
    AppealAttachmentOut,
    AppealAttachmentPresignRequest,
    AppealAttachmentPresignResponse,
    AppealCreateRequest,
    AppealOut,
    AppealResolveRequest,
    BulkReviewRequest,
    BulkReviewResponse,
    DocumentReviewSummaryOut,
    ReviewAssigneeRequest,
    ReviewDecisionRequest,
    ReviewLockOut,
    ReviewNoteCreateRequest,
    ReviewNoteListResponse,
    ReviewNoteOut,
    ReviewNoteTemplateCreateRequest,
    ReviewNoteTemplateListResponse,
    ReviewNoteTemplateOut,
    ReviewNoteUpdateRequest,
    ReviewOut,
    ReviewQueueResponse,
    ReviewQueueSortLiteral,
)

reviews_router = APIRouter(tags=["reviews"])


@reviews_router.get(
    "/workspaces/{ws_id}/review-queue",
    response_model=ReviewQueueResponse,
)
async def list_review_queue(
    ws_id: uuid.UUID,
    scope: Annotated[
        AccessScope, Depends(require(Permission.REVIEW_READ, workspace_id_param="ws_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
    submission_status: Annotated[SubmissionStatusLiteral | None, Query(alias="status")] = None,
    campaign_id: Annotated[uuid.UUID | None, Query()] = None,
    assigned_to: Annotated[uuid.UUID | None, Query()] = None,
    unassigned_only: Annotated[bool, Query()] = False,
    min_ai: Annotated[float | None, Query(ge=0.0, le=100.0)] = None,
    min_similarity: Annotated[float | None, Query(ge=0.0, le=100.0)] = None,
    is_late: Annotated[bool | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=120)] = None,
    sort: Annotated[ReviewQueueSortLiteral, Query()] = "priority",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReviewQueueResponse:
    """List workspace submissions requiring review with filters and dual AI/Similarity metrics."""
    del ws_id
    return await controller.list_queue_from_params(
        scope=scope,
        status_filter=submission_status,
        campaign_id=campaign_id,
        assigned_to=assigned_to,
        unassigned_only=unassigned_only,
        min_ai=min_ai,
        min_similarity=min_similarity,
        is_late=is_late,
        search=q,
        sort=sort,
        limit=limit,
        offset=offset,
    )


@reviews_router.post(
    "/workspaces/{ws_id}/review-queue/bulk",
    response_model=BulkReviewResponse,
)
async def bulk_review_queue_action(
    ws_id: uuid.UUID,
    payload: BulkReviewRequest,
    scope: Annotated[
        AccessScope, Depends(require(Permission.REVIEW_DECIDE, workspace_id_param="ws_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> BulkReviewResponse:
    """Safely bulk-assign reviewers or bulk-approve unflagged pending submissions."""
    del ws_id
    return await controller.bulk_queue_action(scope=scope, payload=payload, ctx=ctx)


@reviews_router.get(
    "/workspaces/{ws_id}/review-templates",
    response_model=ReviewNoteTemplateListResponse,
)
async def list_review_templates(
    ws_id: uuid.UUID,
    scope: Annotated[
        AccessScope, Depends(require(Permission.REVIEW_READ, workspace_id_param="ws_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> ReviewNoteTemplateListResponse:
    """List workspace canned feedback templates."""
    del ws_id
    return await controller.list_templates(scope=scope, locale=ctx.locale)


@reviews_router.post(
    "/workspaces/{ws_id}/review-templates",
    response_model=ReviewNoteTemplateOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_review_template(
    ws_id: uuid.UUID,
    payload: ReviewNoteTemplateCreateRequest,
    scope: Annotated[
        AccessScope, Depends(require(Permission.REVIEW_DECIDE, workspace_id_param="ws_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
) -> ReviewNoteTemplateOut:
    """Create a custom workspace canned feedback template."""
    del ws_id
    return await controller.create_template(scope=scope, payload=payload)


@reviews_router.delete(
    "/workspaces/{ws_id}/review-templates/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_review_template(
    ws_id: uuid.UUID,
    template_id: uuid.UUID,
    scope: Annotated[
        AccessScope, Depends(require(Permission.REVIEW_DECIDE, workspace_id_param="ws_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
) -> Response:
    """Delete a custom workspace canned feedback template."""
    del ws_id
    await controller.delete_template(scope=scope, template_id=template_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@reviews_router.get(
    "/documents/{doc_id}/reviews",
    response_model=DocumentReviewSummaryOut,
)
async def get_document_reviews(
    doc_id: uuid.UUID,
    scope: Annotated[
        AccessScope, Depends(require(Permission.DOCUMENT_READ, document_id_param="doc_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
) -> DocumentReviewSummaryOut:
    """Get document review status, decision history, appeals, lock state & appeal eligibility."""
    return await controller.get_document_review_summary(scope=scope, document_id=doc_id)


@reviews_router.post(
    "/documents/{doc_id}/reviews",
    response_model=ReviewOut,
    status_code=status.HTTP_201_CREATED,
)
async def submit_document_review(
    doc_id: uuid.UUID,
    payload: ReviewDecisionRequest,
    scope: Annotated[
        AccessScope, Depends(require(Permission.REVIEW_DECIDE, document_id_param="doc_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> ReviewOut:
    """Submit an atomic reviewer decision (`approved` | `rejected`)."""
    return await controller.decide_review(scope=scope, document_id=doc_id, payload=payload, ctx=ctx)


@reviews_router.patch(
    "/documents/{doc_id}/assignee",
    response_model=DocumentReviewSummaryOut,
)
async def assign_document_reviewer(
    doc_id: uuid.UUID,
    payload: ReviewAssigneeRequest,
    scope: Annotated[
        AccessScope, Depends(require(Permission.REVIEW_DECIDE, document_id_param="doc_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> DocumentReviewSummaryOut:
    """Assign or unassign a workspace reviewer on a submission."""
    return await controller.assign_reviewer(
        scope=scope, document_id=doc_id, payload=payload, ctx=ctx
    )


@reviews_router.post(
    "/documents/{doc_id}/review-lock",
    response_model=ReviewLockOut,
)
async def acquire_document_review_lock(
    doc_id: uuid.UUID,
    scope: Annotated[
        AccessScope, Depends(require(Permission.REVIEW_DECIDE, document_id_param="doc_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
) -> ReviewLockOut:
    """Acquire or renew a temporary reviewer lock on a submission."""
    return await controller.acquire_review_lock(scope=scope, document_id=doc_id)


@reviews_router.delete(
    "/documents/{doc_id}/review-lock",
    response_model=ReviewLockOut,
)
async def release_document_review_lock(
    doc_id: uuid.UUID,
    scope: Annotated[
        AccessScope, Depends(require(Permission.REVIEW_DECIDE, document_id_param="doc_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
) -> ReviewLockOut:
    """Release an active temporary reviewer lock on a submission."""
    return await controller.release_review_lock(scope=scope, document_id=doc_id)


@reviews_router.get(
    "/documents/{doc_id}/notes",
    response_model=ReviewNoteListResponse,
)
async def list_document_notes(
    doc_id: uuid.UUID,
    scope: Annotated[
        AccessScope, Depends(require(Permission.NOTE_READ, document_id_param="doc_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
) -> ReviewNoteListResponse:
    """List positioned and general notes visible to caller on a submission."""
    return await controller.list_notes(scope=scope, document_id=doc_id)


@reviews_router.post(
    "/documents/{doc_id}/notes",
    response_model=ReviewNoteOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_document_note(
    doc_id: uuid.UUID,
    payload: ReviewNoteCreateRequest,
    scope: Annotated[
        AccessScope, Depends(require(Permission.NOTE_CREATE, document_id_param="doc_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> ReviewNoteOut:
    """Create a general or positioned annotation note on a submission."""
    return await controller.create_note(scope=scope, document_id=doc_id, payload=payload, ctx=ctx)


@reviews_router.patch(
    "/notes/{note_id}",
    response_model=ReviewNoteOut,
)
async def update_review_note(
    note_id: uuid.UUID,
    payload: ReviewNoteUpdateRequest,
    scope: Annotated[
        AccessScope, Depends(require(Permission.NOTE_CREATE, note_id_param="note_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> ReviewNoteOut:
    """Edit an existing note body while preserving immutable revision history."""
    return await controller.update_note(scope=scope, note_id=note_id, payload=payload, ctx=ctx)


@reviews_router.delete(
    "/notes/{note_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_review_note(
    note_id: uuid.UUID,
    scope: Annotated[
        AccessScope, Depends(require(Permission.NOTE_CREATE, note_id_param="note_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> Response:
    """Soft-delete a review note while recording a deletion revision snapshot."""
    await controller.delete_note(scope=scope, note_id=note_id, ctx=ctx)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@reviews_router.post(
    "/documents/{doc_id}/appeals",
    response_model=AppealOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_document_appeal(
    doc_id: uuid.UUID,
    payload: AppealCreateRequest,
    scope: Annotated[
        AccessScope, Depends(require(Permission.APPEAL_CREATE, document_id_param="doc_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> AppealOut:
    """Submit an author appeal against a rejected submission."""
    return await controller.create_appeal(scope=scope, document_id=doc_id, payload=payload, ctx=ctx)


@reviews_router.post(
    "/appeals/{appeal_id}/attachments/presign",
    response_model=AppealAttachmentPresignResponse,
    status_code=status.HTTP_201_CREATED,
)
async def presign_appeal_attachment(
    appeal_id: uuid.UUID,
    payload: AppealAttachmentPresignRequest,
    scope: Annotated[
        AccessScope, Depends(require(Permission.APPEAL_CREATE, appeal_id_param="appeal_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
) -> AppealAttachmentPresignResponse:
    """Issue a short-lived presigned PUT URL for uploading appeal evidence to RustFS."""
    return await controller.presign_appeal_attachment(
        scope=scope, appeal_id=appeal_id, payload=payload
    )


@reviews_router.post(
    "/appeals/{appeal_id}/attachments/{attachment_id}/complete",
    response_model=AppealAttachmentOut,
)
async def complete_appeal_attachment(
    appeal_id: uuid.UUID,
    attachment_id: uuid.UUID,
    scope: Annotated[
        AccessScope, Depends(require(Permission.APPEAL_CREATE, appeal_id_param="appeal_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
) -> AppealAttachmentOut:
    """Confirm appeal evidence upload and enqueue worker magic-bytes/SHA-256 validation."""
    return await controller.complete_appeal_attachment(
        scope=scope, appeal_id=appeal_id, attachment_id=attachment_id
    )


@reviews_router.get(
    "/appeals/{appeal_id}/attachments/{attachment_id}/download",
    response_model=AppealAttachmentDownloadResponse,
)
async def download_appeal_attachment(
    appeal_id: uuid.UUID,
    attachment_id: uuid.UUID,
    scope: Annotated[
        AccessScope, Depends(require(Permission.DOCUMENT_READ, appeal_id_param="appeal_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
) -> AppealAttachmentDownloadResponse:
    """Issue a short-lived presigned GET download URL for validated appeal evidence."""
    return await controller.download_appeal_attachment(
        scope=scope, appeal_id=appeal_id, attachment_id=attachment_id
    )


@reviews_router.post(
    "/appeals/{appeal_id}/resolve",
    response_model=AppealOut,
)
async def resolve_appeal(
    appeal_id: uuid.UUID,
    payload: AppealResolveRequest,
    scope: Annotated[
        AccessScope, Depends(require(Permission.APPEAL_RESOLVE, appeal_id_param="appeal_id"))
    ],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> AppealOut:
    """Resolve an open appeal (`upheld` | `overturned`) and set `documents.is_final = true`."""
    return await controller.resolve_appeal(
        scope=scope, appeal_id=appeal_id, payload=payload, ctx=ctx
    )


@reviews_router.post(
    "/admin/documents/{doc_id}/override",
    response_model=DocumentReviewSummaryOut,
)
async def admin_override_document_submission(
    doc_id: uuid.UUID,
    payload: AdminSubmissionOverrideRequest,
    scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_SUBMISSION_OVERRIDE))],
    controller: Annotated[ReviewController, Depends(get_review_controller)],
    ctx: Annotated[RequestContext, Depends(get_request_context)],
) -> DocumentReviewSummaryOut:
    """System-admin emergency override for finalized/locked submissions (always audited)."""
    return await controller.admin_override_submission(
        scope=scope, document_id=doc_id, payload=payload, ctx=ctx
    )
