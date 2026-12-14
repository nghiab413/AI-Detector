"""Layer 2: ReviewController managing transactions, post-commit SSE/emails & service calls."""

import uuid
from typing import cast

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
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
    ReviewQueueFilters,
    ReviewQueueResponse,
    ReviewQueueSortLiteral,
)
from app.services.appeals import AppealService
from app.services.auth import RequestContext
from app.services.developer import DeveloperService
from app.services.notifications import NotificationService
from app.services.queue import JobQueueService, QueueName
from app.services.realtime import RealtimePublisher
from app.services.reviews import ReviewPostCommitEffects, ReviewService

logger = structlog.get_logger(__name__)


class ReviewController:
    """Orchestrate Review Queue, Decisions, Notes, Templates, Appeals & Admin Override."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        reviews: ReviewService,
        appeals: AppealService,
        notifications: NotificationService,
        realtime: RealtimePublisher | None = None,
        queue: JobQueueService | None = None,
        developer: DeveloperService | None = None,
    ) -> None:
        self._session = session
        self._reviews = reviews
        self._appeals = appeals
        self._notifications = notifications
        self._realtime = realtime
        self._queue = queue
        self._developer = developer

    async def _stage_webhooks(
        self,
        *,
        workspace_id: uuid.UUID | None,
        event_type: str,
        payload: dict[str, object],
    ) -> list[uuid.UUID]:
        if self._developer is None or workspace_id is None:
            return []
        return await self._developer.stage_workspace_event_deliveries(
            self._session,
            workspace_id=workspace_id,
            event_type=event_type,
            data=payload,
        )

    async def _enqueue_webhooks(self, delivery_ids: list[uuid.UUID]) -> None:
        if self._queue is None:
            return
        for delivery_id in delivery_ids:
            try:
                await self._queue.enqueue(
                    "deliver_webhook_job",
                    str(delivery_id),
                    queue="default",
                    job_id=f"whdel:{delivery_id}",
                )
            except Exception:
                logger.warning("review_webhook_enqueue_failed", delivery_id=str(delivery_id))

    async def _dispatch_after_commit(self, effects: ReviewPostCommitEffects) -> None:
        for plan in effects.notifications:
            try:
                await self._notifications.emit_post_commit(plan)
            except Exception:
                logger.warning("review_notification_dispatch_failed", exc_info=True)
        if self._realtime is not None:
            for evt in effects.sse_events:
                try:
                    await self._realtime.publish_to_users(
                        evt.recipient_ids,
                        event_type=evt.event_type,
                        data=evt.data,
                    )
                except Exception:
                    logger.warning("review_sse_dispatch_failed", event_type=evt.event_type)
        if self._queue is not None:
            for task in effects.worker_tasks:
                try:
                    await self._queue.enqueue(
                        task.job_type,
                        *task.args,
                        queue=cast(QueueName, task.queue),
                        job_id=task.job_id,
                    )
                except Exception:
                    logger.warning("review_worker_enqueue_failed", job_type=task.job_type)

    async def list_queue(
        self,
        *,
        scope: AccessScope,
        filters: ReviewQueueFilters,
    ) -> ReviewQueueResponse:
        """List workspace review queue with counts and filters."""
        return await self._reviews.list_queue(self._session, scope=scope, filters=filters)

    async def list_queue_from_params(
        self,
        *,
        scope: AccessScope,
        status_filter: SubmissionStatusLiteral | None,
        campaign_id: uuid.UUID | None,
        assigned_to: uuid.UUID | None,
        unassigned_only: bool,
        min_ai: float | None,
        min_similarity: float | None,
        is_late: bool | None,
        search: str | None,
        sort: ReviewQueueSortLiteral,
        limit: int,
        offset: int,
    ) -> ReviewQueueResponse:
        """Assemble `ReviewQueueFilters` inside Layer 2 so routes never import repositories."""
        filters = ReviewQueueFilters(
            status=status_filter,
            campaign_id=campaign_id,
            assigned_to=assigned_to,
            unassigned_only=unassigned_only,
            min_ai=min_ai,
            min_similarity=min_similarity,
            is_late=is_late,
            search=search,
            sort=sort,
            limit=limit,
            offset=offset,
        )
        return await self.list_queue(scope=scope, filters=filters)

    async def bulk_queue_action(
        self,
        *,
        scope: AccessScope,
        payload: BulkReviewRequest,
        ctx: RequestContext,
    ) -> BulkReviewResponse:
        """Execute safe bulk review queue action inside one transaction."""
        result, effects = await self._reviews.bulk_queue_action(
            self._session, scope=scope, payload=payload, ctx=ctx
        )
        await self._session.commit()
        await self._dispatch_after_commit(effects)
        return result

    async def get_document_review_summary(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> DocumentReviewSummaryOut:
        """Load review summary, decisions, appeals, and lock state for a document."""
        return await self._reviews.get_document_review_summary(
            self._session, scope=scope, document_id=document_id
        )

    async def acquire_review_lock(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> ReviewLockOut:
        """Acquire or renew temporary review lock on a document."""
        lock_out, effects = await self._reviews.acquire_review_lock(
            self._session, scope=scope, document_id=document_id
        )
        await self._session.commit()
        await self._dispatch_after_commit(effects)
        return lock_out

    async def release_review_lock(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> ReviewLockOut:
        """Release temporary review lock on a document."""
        lock_out, effects = await self._reviews.release_review_lock(
            self._session, scope=scope, document_id=document_id
        )
        await self._session.commit()
        await self._dispatch_after_commit(effects)
        return lock_out

    async def assign_reviewer(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: ReviewAssigneeRequest,
        ctx: RequestContext,
    ) -> DocumentReviewSummaryOut:
        """Assign or unassign a workspace reviewer to a document."""
        summary, effects = await self._reviews.assign_reviewer(
            self._session, scope=scope, document_id=document_id, payload=payload, ctx=ctx
        )
        await self._session.commit()
        await self._dispatch_after_commit(effects)
        return summary

    async def decide_review(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: ReviewDecisionRequest,
        ctx: RequestContext,
    ) -> ReviewOut:
        """Record a reviewer decision atomically and broadcast events after commit."""
        review_out, effects = await self._reviews.decide_review(
            self._session, scope=scope, document_id=document_id, payload=payload, ctx=ctx
        )
        wh_tasks = await self._stage_webhooks(
            workspace_id=scope.workspace_id,
            event_type="review.decided",
            payload={
                "review_id": str(review_out.id),
                "document_id": str(document_id),
                "decision": review_out.decision,
                "reviewer_id": str(review_out.reviewer_id),
            },
        )
        await self._session.commit()
        await self._dispatch_after_commit(effects)
        await self._enqueue_webhooks(wh_tasks)
        return review_out

    async def list_notes(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> ReviewNoteListResponse:
        """List document annotation notes respecting internal/author_visible isolation."""
        return await self._reviews.list_notes(self._session, scope=scope, document_id=document_id)

    async def create_note(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: ReviewNoteCreateRequest,
        ctx: RequestContext,
    ) -> ReviewNoteOut:
        """Create a new positioned or general review note."""
        note_out, effects = await self._reviews.create_note(
            self._session, scope=scope, document_id=document_id, payload=payload, ctx=ctx
        )
        await self._session.commit()
        await self._dispatch_after_commit(effects)
        return note_out

    async def update_note(
        self,
        *,
        scope: AccessScope,
        note_id: uuid.UUID,
        payload: ReviewNoteUpdateRequest,
        ctx: RequestContext,
    ) -> ReviewNoteOut:
        """Edit an existing note and commit its revision snapshot."""
        note_out = await self._reviews.update_note(
            self._session, scope=scope, note_id=note_id, payload=payload, ctx=ctx
        )
        await self._session.commit()
        return note_out

    async def delete_note(
        self,
        *,
        scope: AccessScope,
        note_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Soft-delete a note and commit its revision snapshot."""
        await self._reviews.delete_note(self._session, scope=scope, note_id=note_id, ctx=ctx)
        await self._session.commit()

    async def list_templates(
        self,
        *,
        scope: AccessScope,
        locale: str,
    ) -> ReviewNoteTemplateListResponse:
        """List custom and built-in canned templates for a workspace."""
        return await self._reviews.list_templates(self._session, scope=scope, locale=locale)

    async def create_template(
        self,
        *,
        scope: AccessScope,
        payload: ReviewNoteTemplateCreateRequest,
    ) -> ReviewNoteTemplateOut:
        """Create a new custom workspace review template."""
        out = await self._reviews.create_template(self._session, scope=scope, payload=payload)
        await self._session.commit()
        return out

    async def delete_template(
        self,
        *,
        scope: AccessScope,
        template_id: uuid.UUID,
    ) -> None:
        """Delete a custom workspace review template."""
        await self._reviews.delete_template(self._session, scope=scope, template_id=template_id)
        await self._session.commit()

    async def create_appeal(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: AppealCreateRequest,
        ctx: RequestContext,
    ) -> AppealOut:
        """Submit an author appeal on a rejected submission."""
        appeal_out, effects = await self._appeals.create_appeal(
            self._session, scope=scope, document_id=document_id, payload=payload, ctx=ctx
        )
        wh_tasks = await self._stage_webhooks(
            workspace_id=scope.workspace_id,
            event_type="appeal.created",
            payload={
                "appeal_id": str(appeal_out.id),
                "document_id": str(document_id),
                "author_id": str(appeal_out.author_id),
                "status": appeal_out.status,
            },
        )
        await self._session.commit()
        await self._dispatch_after_commit(effects)
        await self._enqueue_webhooks(wh_tasks)
        return appeal_out

    async def presign_appeal_attachment(
        self,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
        payload: AppealAttachmentPresignRequest,
    ) -> AppealAttachmentPresignResponse:
        """Issue presigned PUT URL for an appeal evidence file."""
        resp = await self._appeals.presign_attachment(
            self._session, scope=scope, appeal_id=appeal_id, payload=payload
        )
        await self._session.commit()
        return resp

    async def complete_appeal_attachment(
        self,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
        attachment_id: uuid.UUID,
    ) -> AppealAttachmentOut:
        """Confirm uploaded evidence file and enqueue worker validation."""
        out, effects = await self._appeals.complete_attachment(
            self._session, scope=scope, appeal_id=appeal_id, attachment_id=attachment_id
        )
        await self._session.commit()
        await self._dispatch_after_commit(effects)
        return out

    async def download_appeal_attachment(
        self,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
        attachment_id: uuid.UUID,
    ) -> AppealAttachmentDownloadResponse:
        """Issue short-lived presigned GET download URL for validated appeal evidence."""
        return await self._appeals.get_attachment_download_url(
            self._session, scope=scope, appeal_id=appeal_id, attachment_id=attachment_id
        )

    async def resolve_appeal(
        self,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
        payload: AppealResolveRequest,
        ctx: RequestContext,
    ) -> AppealOut:
        """Resolve an open appeal and lock `documents.is_final = true`."""
        appeal_out, effects = await self._appeals.resolve_appeal(
            self._session, scope=scope, appeal_id=appeal_id, payload=payload, ctx=ctx
        )
        wh_tasks = await self._stage_webhooks(
            workspace_id=scope.workspace_id,
            event_type="appeal.resolved",
            payload={
                "appeal_id": str(appeal_out.id),
                "document_id": str(appeal_out.document_id),
                "status": appeal_out.status,
                "resolved_by": str(appeal_out.resolved_by) if appeal_out.resolved_by else None,
            },
        )
        await self._session.commit()
        await self._dispatch_after_commit(effects)
        await self._enqueue_webhooks(wh_tasks)
        return appeal_out

    async def admin_override_submission(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: AdminSubmissionOverrideRequest,
        ctx: RequestContext,
    ) -> DocumentReviewSummaryOut:
        """Execute system-admin emergency override with mandatory audit logging."""
        summary, effects = await self._reviews.admin_override_submission(
            self._session, scope=scope, document_id=document_id, payload=payload, ctx=ctx
        )
        await self._session.commit()
        await self._dispatch_after_commit(effects)
        return summary
