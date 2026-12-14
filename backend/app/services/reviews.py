"""Layer 3: HTTP-agnostic Review Queue, Decision State Machine, Locks & Annotations service."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.i18n import DEFAULT_LOCALE, normalize_locale
from app.core.policy import AccessScope
from app.models.document import Document
from app.models.review import Review, ReviewNote, ReviewNoteRevision, ReviewNoteTemplate
from app.repositories.review_repository import (
    ReviewQueueRow,
    ReviewRepository,
)
from app.schemas.audit import AuditEventCreate
from app.schemas.document import MediaKindLiteral, SubmissionStatusLiteral
from app.schemas.review import (
    AdminSubmissionOverrideRequest,
    BulkReviewRequest,
    BulkReviewResponse,
    BulkReviewSkippedItem,
    DocumentReviewSummaryOut,
    NoteAnchorTypeLiteral,
    NoteRevisionActionLiteral,
    NoteVisibilityLiteral,
    ReviewAssigneeRequest,
    ReviewDecisionLiteral,
    ReviewDecisionRequest,
    ReviewLockOut,
    ReviewNoteCreateRequest,
    ReviewNoteListResponse,
    ReviewNoteOut,
    ReviewNoteRevisionOut,
    ReviewNoteTemplateCreateRequest,
    ReviewNoteTemplateListResponse,
    ReviewNoteTemplateOut,
    ReviewNoteUpdateRequest,
    ReviewOut,
    ReviewQueueCountsOut,
    ReviewQueueFilters,
    ReviewQueueItemOut,
    ReviewQueueResponse,
)
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.notifications import NotificationDispatchPlan, NotificationService
from app.services.realtime import RealtimePublisher

_DECIDABLE_STATUSES: frozenset[str] = frozenset({"pending_review", "flagged"})
_MIN_DECISION_REASON_LEN = 10
_TEMPLATE_NS = uuid.UUID("93a120fb-8e8f-4f5a-9b34-e921c27a11f0")

_BUILTIN_TEMPLATES: dict[str, tuple[tuple[str, str, str, NoteVisibilityLiteral], ...]] = {
    "vi": (
        (
            "ai-clarification",
            "Yêu cầu giải trình quy trình soạn thảo",
            "Hệ thống ghi nhận một số đoạn văn có chỉ số ước lượng AI cao. Vui lòng cung cấp "
            "bản nháp hoặc nguồn tham khảo để hỗ trợ kiểm duyệt.",
            "author_visible",
        ),
        (
            "citation-missing",
            "Bổ sung trích dẫn nguồn tham khảo",
            "Một số nội dung trùng khớp với tài liệu tham chiếu nhưng chưa có trích dẫn đầy đủ. "
            "Vui lòng rà soát và bổ sung nguồn trích dẫn đúng chuẩn.",
            "author_visible",
        ),
        (
            "internal-escalation",
            "Cần kiểm duyệt chéo nội bộ",
            "Bài nộp có tín hiệu đáng chú ý trên cả trục AI và Tương đồng; đề nghị reviewer "
            "thứ hai đối chiếu trước khi chốt quyết định cuối.",
            "internal",
        ),
    ),
    "en": (
        (
            "ai-clarification",
            "Request drafting process clarification",
            "Automated analysis flagged elevated AI probability on several passages. Please "
            "provide draft history or source notes to assist review.",
            "author_visible",
        ),
        (
            "citation-missing",
            "Add missing source citations",
            "Several passages overlap with reference material without proper attribution. "
            "Please review and add complete citations.",
            "author_visible",
        ),
        (
            "internal-escalation",
            "Internal secondary review requested",
            "Submission exhibits notable signals on both AI and Similarity axes; requesting "
            "a second reviewer check before finalizing the decision.",
            "internal",
        ),
    ),
}


@dataclass(frozen=True, slots=True)
class SseBroadcastEvent:
    """Deferred SSE frame emitted after DB commit."""

    recipient_ids: tuple[uuid.UUID, ...]
    event_type: str
    data: dict[str, object]


@dataclass(frozen=True, slots=True)
class QueuedWorkerTask:
    """Deferred worker task enqueued after DB commit."""

    job_type: str
    args: tuple[object, ...]
    queue: str = "default"
    job_id: str | None = None


@dataclass(frozen=True, slots=True)
class ReviewPostCommitEffects:
    """Bundle of post-commit notifications, SSE frames, and worker tasks."""

    notifications: tuple[NotificationDispatchPlan, ...] = ()
    sse_events: tuple[SseBroadcastEvent, ...] = ()
    worker_tasks: tuple[QueuedWorkerTask, ...] = ()


@dataclass(slots=True)
class _EligibilityResult:
    can_appeal: bool
    reason_code: str | None = None
    deadline: datetime | None = None
    window_days: int = 7


def _is_reviewer_scope(scope: AccessScope) -> bool:
    return scope.system_role == "admin" or scope.workspace_role == "reviewer"


def build_review_lock_out(
    doc: Document,
    *,
    actor_id: uuid.UUID,
    locked_by_name: str | None,
    now: datetime,
) -> ReviewLockOut:
    """Convert raw lock columns on `Document` into a clean active-aware DTO."""
    active = (
        doc.review_locked_by is not None
        and doc.review_locked_until is not None
        and doc.review_locked_until > now
    )
    if not active:
        return ReviewLockOut(document_id=doc.id, is_active=False, is_locked_by_me=False)
    return ReviewLockOut(
        document_id=doc.id,
        locked_by=doc.review_locked_by,
        locked_by_name=locked_by_name,
        locked_until=doc.review_locked_until,
        is_locked_by_me=doc.review_locked_by == actor_id,
        is_active=True,
    )


def map_review_out(row: Review, *, names: dict[uuid.UUID, str]) -> ReviewOut:
    """Map a `Review` ORM model into its public DTO."""
    return ReviewOut(
        id=row.id,
        document_id=row.document_id,
        document_version_id=row.document_version_id,
        workspace_id=row.workspace_id,
        reviewer_id=row.reviewer_id,
        reviewer_name=names.get(row.reviewer_id),
        decision=cast(ReviewDecisionLiteral, row.decision),
        previous_status=cast(SubmissionStatusLiteral, row.previous_status),
        resulting_status=cast(SubmissionStatusLiteral, row.resulting_status),
        reason=row.reason,
        is_admin_override=row.is_admin_override,
        created_at=row.created_at,
    )


def map_note_out(
    note: ReviewNote,
    *,
    revisions: list[ReviewNoteRevision],
    names: dict[uuid.UUID, str],
    roles: dict[uuid.UUID, str],
) -> ReviewNoteOut:
    """Map a `ReviewNote` + revisions into its response DTO."""
    return ReviewNoteOut(
        id=note.id,
        document_id=note.document_id,
        document_version_id=note.document_version_id,
        workspace_id=note.workspace_id,
        author_id=note.author_id,
        author_name=names.get(note.author_id),
        author_role=roles.get(note.author_id),
        visibility=cast(NoteVisibilityLiteral, note.visibility),
        anchor_type=cast(NoteAnchorTypeLiteral, note.anchor_type),
        anchor_json=dict(note.anchor_json) if note.anchor_json else None,
        body=note.body,
        is_edited=note.is_edited,
        edited_at=note.edited_at,
        deleted_at=note.deleted_at,
        created_at=note.created_at,
        revisions=[
            ReviewNoteRevisionOut(
                id=rev.id,
                note_id=rev.note_id,
                actor_id=rev.actor_id,
                actor_name=names.get(rev.actor_id),
                action=cast(NoteRevisionActionLiteral, rev.action),
                previous_body=rev.previous_body,
                new_body=rev.new_body,
                created_at=rev.created_at,
            )
            for rev in revisions
        ],
    )


def validate_review_decision_transition(
    *,
    current_status: str,
    is_final: bool,
    decision: ReviewDecisionLiteral,
    reason: str | None,
) -> None:
    """Enforce strict submission state transitions and mandatory decision reasons."""
    if is_final:
        raise AppError(
            status_code=HTTPStatus.CONFLICT,
            code="SUBMISSION_FINALIZED",
            message="Bài nộp đã khóa kết quả cuối cùng và không thể duyệt lại.",
            message_key="SUBMISSION_FINALIZED",
        )
    if current_status in ("approved", "rejected"):
        raise AppError(
            status_code=HTTPStatus.CONFLICT,
            code="REVIEW_CONFLICT",
            message="Bài nộp này đã được kiểm duyệt trước đó.",
            message_key="REVIEW_CONFLICT",
        )
    if current_status not in _DECIDABLE_STATUSES:
        raise AppError(
            status_code=HTTPStatus.CONFLICT,
            code="INVALID_STATE_TRANSITION",
            message="Trạng thái hiện tại của bài nộp chưa cho phép ra quyết định duyệt.",
            message_key="INVALID_STATE_TRANSITION",
        )
    needs_reason = decision == "rejected" or (
        current_status == "flagged" and decision == "approved"
    )
    if needs_reason and (reason is None or len(reason.strip()) < _MIN_DECISION_REASON_LEN):
        raise AppError(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            code="REASON_REQUIRED",
            message="Cần nhập lý do tối thiểu 10 ký tự khi từ chối hoặc duyệt bài bị gắn cờ.",
            message_key="REASON_REQUIRED",
        )


def compute_appeal_eligibility(
    *,
    doc: Document,
    actor_id: uuid.UUID,
    latest_rejected: Review | None,
    existing_appeal_count: int,
    has_open_appeal: bool,
    appeal_window_days: int,
    max_appeals_per_review: int,
    now: datetime,
) -> _EligibilityResult:
    """Pure rule check determining whether `actor_id` can submit an appeal right now."""
    if doc.owner_id != actor_id:
        return _EligibilityResult(False, "NOT_DOCUMENT_OWNER", None, appeal_window_days)
    if doc.is_final:
        return _EligibilityResult(False, "SUBMISSION_FINALIZED", None, appeal_window_days)
    if has_open_appeal or doc.submission_status == "appealed":
        return _EligibilityResult(False, "APPEAL_ALREADY_OPEN", None, appeal_window_days)
    if doc.submission_status != "rejected" or latest_rejected is None:
        return _EligibilityResult(False, "APPEAL_NOT_ALLOWED", None, appeal_window_days)
    if appeal_window_days <= 0:
        return _EligibilityResult(False, "APPEALS_DISABLED", None, appeal_window_days)
    deadline = latest_rejected.created_at + timedelta(days=appeal_window_days)
    if now > deadline:
        return _EligibilityResult(False, "APPEAL_WINDOW_EXPIRED", deadline, appeal_window_days)
    if existing_appeal_count >= max_appeals_per_review:
        return _EligibilityResult(False, "APPEAL_LIMIT_REACHED", deadline, appeal_window_days)
    return _EligibilityResult(True, None, deadline, appeal_window_days)


def _doc_snapshot(doc: Document) -> dict[str, object]:
    return {
        "submission_status": doc.submission_status,
        "is_final": doc.is_final,
        "assigned_reviewer_id": str(doc.assigned_reviewer_id) if doc.assigned_reviewer_id else None,
    }


def _not_found(msg: str = "Không tìm thấy tài nguyên.") -> AppError:
    return AppError(
        status_code=HTTPStatus.NOT_FOUND,
        code="RESOURCE_NOT_FOUND",
        message=msg,
        message_key="RESOURCE_NOT_FOUND",
    )


class ReviewService:
    """Business logic for Review Queue, Locking, Decisions, Notes, Templates & Admin Override."""

    def __init__(
        self,
        *,
        settings: Settings,
        audit: AuditService,
        notifications: NotificationService,
        realtime: RealtimePublisher | None = None,
        repo: ReviewRepository | None = None,
    ) -> None:
        self._settings = settings
        self._audit = audit
        self._notifications = notifications
        self._realtime = realtime
        self._repo = repo or ReviewRepository()

    async def list_queue(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        filters: ReviewQueueFilters,
    ) -> ReviewQueueResponse:
        """List workspace review queue rows with counts, lock state, and dual AI/Similarity axes."""
        now = datetime.now(UTC)
        rows, counts, total = await self._repo.list_review_queue(
            session, scope=scope, filters=filters
        )
        items = [
            self._map_queue_row(
                r,
                actor_id=scope.actor_id,
                now=now,
                is_admin=(scope.system_role == "admin"),
            )
            for r in rows
        ]
        counts_out = ReviewQueueCountsOut(
            flagged=counts.get("flagged", 0),
            appealed=counts.get("appealed", 0),
            pending_review=counts.get("pending_review", 0),
            approved=counts.get("approved", 0),
            rejected=counts.get("rejected", 0),
            total=sum(counts.values()),
        )
        return ReviewQueueResponse(
            items=items,
            counts=counts_out,
            total=total,
            limit=filters.limit,
            offset=filters.offset,
        )

    def _map_queue_row(
        self,
        row: ReviewQueueRow,
        *,
        actor_id: uuid.UUID,
        now: datetime,
        is_admin: bool = False,
    ) -> ReviewQueueItemOut:
        doc = row.document
        blind_active = (
            row.blind_grading
            and not is_admin
            and doc.submission_status not in ("approved", "rejected")
        )
        owner_id_out: uuid.UUID | None = None if blind_active else doc.owner_id
        owner_name_out = (
            f"Anonymous #{doc.id.hex[:6].upper()}" if blind_active else row.owner_name
        )
        return ReviewQueueItemOut(
            document_id=doc.id,
            workspace_id=doc.workspace_id,
            campaign_id=doc.campaign_id,
            campaign_title=row.campaign_title,
            title=doc.title,
            owner_id=owner_id_out,
            owner_name=owner_name_out,
            blind_grading_active=blind_active,
            current_version_id=doc.current_version_id,
            media_kind=cast(MediaKindLiteral, row.media_kind) if row.media_kind else None,
            submission_status=cast(SubmissionStatusLiteral, doc.submission_status),
            is_final=doc.is_final,
            is_late=doc.is_late,
            has_cross_author_duplicate=doc.has_cross_author_duplicate,
            ai_probability=row.ai_probability,
            similarity_score=row.similarity_score,
            assigned_reviewer_id=doc.assigned_reviewer_id,
            assigned_reviewer_name=row.assigned_reviewer_name,
            review_lock=build_review_lock_out(
                doc, actor_id=actor_id, locked_by_name=row.locked_by_name, now=now
            ),
            open_appeal_id=row.open_appeal_id,
            notes_count=row.notes_count,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
        )

    async def get_document_review_summary(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        appeals_out_builder: object = None,
    ) -> DocumentReviewSummaryOut:
        """Load review state, decision history, lock metadata, and appeal eligibility."""
        del appeals_out_builder
        doc = await self._repo.get_document_scoped(session, scope=scope, document_id=document_id)
        if doc is None:
            raise _not_found("Không tìm thấy tài liệu.")

        now = datetime.now(UTC)
        reviews = await self._repo.list_reviews_for_document(
            session, scope=scope, document_id=doc.id
        )
        appeals, att_map = await self._repo.list_appeals_for_document(
            session, scope=scope, document_id=doc.id
        )
        appeal_window = 7
        if doc.campaign_id is not None:
            camp = await self._repo.get_campaign_scoped(
                session, scope=scope, campaign_id=doc.campaign_id
            )
            if camp is not None:
                appeal_window = int(camp.appeal_window_days)

        user_ids: list[uuid.UUID] = [r.reviewer_id for r in reviews]
        for ap in appeals:
            user_ids.append(ap.author_id)
            if ap.resolved_by is not None:
                user_ids.append(ap.resolved_by)
        if doc.assigned_reviewer_id is not None:
            user_ids.append(doc.assigned_reviewer_id)
        if doc.review_locked_by is not None:
            user_ids.append(doc.review_locked_by)
        names = await self._repo.load_user_names(session, user_ids=user_ids)

        latest_rejected = next((r for r in reviews if r.decision == "rejected"), None)
        existing_for_latest = (
            sum(1 for a in appeals if a.review_id == latest_rejected.id)
            if latest_rejected is not None
            else 0
        )
        has_open = any(a.status == "open" for a in appeals)
        elig = compute_appeal_eligibility(
            doc=doc,
            actor_id=scope.actor_id,
            latest_rejected=latest_rejected,
            existing_appeal_count=existing_for_latest,
            has_open_appeal=has_open,
            appeal_window_days=appeal_window,
            max_appeals_per_review=self._settings.max_appeals_per_review,
            now=now,
        )

        from app.services.appeals import map_appeal_out

        is_reviewer = _is_reviewer_scope(scope)
        lock_out = (
            build_review_lock_out(
                doc,
                actor_id=scope.actor_id,
                locked_by_name=(names.get(doc.review_locked_by) if doc.review_locked_by else None),
                now=now,
            )
            if is_reviewer
            else None
        )
        return DocumentReviewSummaryOut(
            document_id=doc.id,
            workspace_id=doc.workspace_id,
            campaign_id=doc.campaign_id,
            title=doc.title,
            submission_status=cast(SubmissionStatusLiteral, doc.submission_status),
            is_final=doc.is_final,
            is_late=doc.is_late,
            assigned_reviewer_id=doc.assigned_reviewer_id if is_reviewer else None,
            assigned_reviewer_name=(
                names.get(doc.assigned_reviewer_id)
                if is_reviewer and doc.assigned_reviewer_id
                else None
            ),
            review_lock=lock_out,
            can_appeal=elig.can_appeal,
            appeal_disabled_reason=elig.reason_code,
            appeal_deadline=elig.deadline,
            appeal_window_days=appeal_window,
            reviews=[map_review_out(r, names=names) for r in reviews],
            appeals=[
                map_appeal_out(a, attachments=att_map.get(a.id, []), names=names) for a in appeals
            ],
        )

    async def acquire_review_lock(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> tuple[ReviewLockOut, ReviewPostCommitEffects]:
        """Acquire or renew a temporary reviewer lock (`SELECT ... FOR UPDATE`)."""
        doc = await self._repo.get_document_scoped(
            session, scope=scope, document_id=document_id, for_update=True
        )
        if doc is None:
            raise _not_found("Không tìm thấy tài liệu.")

        now = datetime.now(UTC)
        if (
            doc.review_locked_by is not None
            and doc.review_locked_by != scope.actor_id
            and doc.review_locked_until is not None
            and doc.review_locked_until > now
        ):
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="REVIEW_LOCKED",
                message="Bài nộp đang được kiểm duyệt viên khác khóa xử lý.",
                message_key="REVIEW_LOCKED",
            )

        doc.review_locked_by = scope.actor_id
        doc.review_locked_until = now + timedelta(minutes=self._settings.review_lock_ttl_minutes)
        await session.flush()

        names = await self._repo.load_user_names(session, user_ids=[scope.actor_id])
        lock_out = build_review_lock_out(
            doc, actor_id=scope.actor_id, locked_by_name=names.get(scope.actor_id), now=now
        )
        reviewers = await self._repo.list_workspace_reviewer_ids(session, scope=scope)
        sse = SseBroadcastEvent(
            recipient_ids=tuple(reviewers),
            event_type="review.lock_changed",
            data=lock_out.model_dump(mode="json"),
        )
        return lock_out, ReviewPostCommitEffects(sse_events=(sse,))

    async def release_review_lock(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> tuple[ReviewLockOut, ReviewPostCommitEffects]:
        """Release an active review lock (lock holder or Workspace Owner only)."""
        doc = await self._repo.get_document_scoped(
            session, scope=scope, document_id=document_id, for_update=True
        )
        if doc is None:
            raise _not_found("Không tìm thấy tài liệu.")

        now = datetime.now(UTC)
        is_other_active = (
            doc.review_locked_by is not None
            and doc.review_locked_by != scope.actor_id
            and doc.review_locked_until is not None
            and doc.review_locked_until > now
        )
        if is_other_active and not scope.is_workspace_owner:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Chỉ người đang giữ khóa hoặc chủ workspace mới được nhả khóa duyệt.",
                message_key="FORBIDDEN",
            )

        doc.review_locked_by = None
        doc.review_locked_until = None
        await session.flush()

        lock_out = ReviewLockOut(document_id=doc.id, is_active=False, is_locked_by_me=False)
        reviewers = await self._repo.list_workspace_reviewer_ids(session, scope=scope)
        sse = SseBroadcastEvent(
            recipient_ids=tuple(reviewers),
            event_type="review.lock_changed",
            data=lock_out.model_dump(mode="json"),
        )
        return lock_out, ReviewPostCommitEffects(sse_events=(sse,))

    async def assign_reviewer(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: ReviewAssigneeRequest,
        ctx: RequestContext,
    ) -> tuple[DocumentReviewSummaryOut, ReviewPostCommitEffects]:
        """Assign or clear `assigned_reviewer_id` after verifying reviewer membership."""
        doc = await self._repo.get_document_scoped(
            session, scope=scope, document_id=document_id, for_update=True
        )
        if doc is None:
            raise _not_found("Không tìm thấy tài liệu.")

        if payload.assigned_reviewer_id is not None:
            valid = await self._repo.is_workspace_reviewer(
                session, scope=scope, user_id=payload.assigned_reviewer_id
            )
            if not valid:
                raise AppError(
                    status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                    code="INVALID_ASSIGNEE",
                    message="Người được phân công phải là kiểm duyệt viên của workspace này.",
                    message_key="INVALID_ASSIGNEE",
                )

        before = _doc_snapshot(doc)
        doc.assigned_reviewer_id = payload.assigned_reviewer_id
        await session.flush()

        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="review.assigned",
                actor_user_id=scope.actor_id,
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"before": before, "after": _doc_snapshot(doc)},
            ),
        )
        reviewers = await self._repo.list_workspace_reviewer_ids(session, scope=scope)
        sse = SseBroadcastEvent(
            recipient_ids=tuple(reviewers),
            event_type="review.assigned",
            data={
                "document_id": str(doc.id),
                "workspace_id": str(doc.workspace_id),
                "assigned_reviewer_id": (
                    str(doc.assigned_reviewer_id) if doc.assigned_reviewer_id else None
                ),
            },
        )
        summary = await self.get_document_review_summary(session, scope=scope, document_id=doc.id)
        return summary, ReviewPostCommitEffects(sse_events=(sse,))

    async def decide_review(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: ReviewDecisionRequest,
        ctx: RequestContext,
    ) -> tuple[ReviewOut, ReviewPostCommitEffects]:
        """Atomically record a reviewer decision with `FOR UPDATE` concurrency safety."""
        doc = await self._repo.get_document_scoped(
            session, scope=scope, document_id=document_id, for_update=True
        )
        if doc is None:
            raise _not_found("Không tìm thấy tài liệu.")

        now = datetime.now(UTC)
        self._assert_lock_allows_decision(
            doc, scope=scope, force_takeover=payload.force_takeover, now=now
        )
        validate_review_decision_transition(
            current_status=doc.submission_status,
            is_final=doc.is_final,
            decision=payload.decision,
            reason=payload.reason,
        )

        before = _doc_snapshot(doc)
        previous_status = doc.submission_status
        doc.submission_status = payload.decision
        doc.review_locked_by = None
        doc.review_locked_until = None

        review = await self._repo.create_review(
            session,
            review=Review(
                document_id=doc.id,
                document_version_id=doc.current_version_id,
                workspace_id=doc.workspace_id,
                reviewer_id=scope.actor_id,
                decision=payload.decision,
                previous_status=previous_status,
                resulting_status=payload.decision,
                reason=payload.reason,
                is_admin_override=False,
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="review.decided",
                actor_user_id=scope.actor_id,
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "review_id": str(review.id),
                    "decision": payload.decision,
                    "before": before,
                    "after": _doc_snapshot(doc),
                },
            ),
        )

        names = await self._repo.load_user_names(session, user_ids=[scope.actor_id])
        review_out = map_review_out(review, names=names)
        notif_plan = await self._stage_decision_notification(
            session, doc=doc, review=review, locale=ctx.locale
        )
        reviewers = await self._repo.list_workspace_reviewer_ids(session, scope=scope)
        recipients = tuple(dict.fromkeys([doc.owner_id, *reviewers]))
        sse = SseBroadcastEvent(
            recipient_ids=recipients,
            event_type="review.decided",
            data={
                "document_id": str(doc.id),
                "workspace_id": str(doc.workspace_id),
                "review_id": str(review.id),
                "decision": payload.decision,
                "submission_status": doc.submission_status,
                "is_final": doc.is_final,
            },
        )
        return review_out, ReviewPostCommitEffects(
            notifications=(notif_plan,),
            sse_events=(sse,),
        )

    def _assert_lock_allows_decision(
        self,
        doc: Document,
        *,
        scope: AccessScope,
        force_takeover: bool,
        now: datetime,
    ) -> None:
        other_locked = (
            doc.review_locked_by is not None
            and doc.review_locked_by != scope.actor_id
            and doc.review_locked_until is not None
            and doc.review_locked_until > now
        )
        if other_locked and not (force_takeover and scope.is_workspace_owner):
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="REVIEW_LOCKED",
                message="Bài nộp đang được kiểm duyệt viên khác khóa xử lý.",
                message_key="REVIEW_LOCKED",
            )

    async def _stage_decision_notification(
        self,
        session: AsyncSession,
        *,
        doc: Document,
        review: Review,
        locale: str,
    ) -> NotificationDispatchPlan:
        lang = normalize_locale(locale) or DEFAULT_LOCALE
        approved = review.decision == "approved"
        if lang == "en":
            title = (
                f"Submission approved: {doc.title}"
                if approved
                else f"Submission rejected: {doc.title}"
            )
            body = (
                "Your submission has been approved by a reviewer."
                if approved
                else f"Your submission was rejected. Reason: {review.reason or '-'}"
            )
        else:
            title = (
                f"Bài nộp đã được phê duyệt: {doc.title}"
                if approved
                else f"Bài nộp bị từ chối: {doc.title}"
            )
            body = (
                "Kiểm duyệt viên đã phê duyệt bài nộp của bạn."
                if approved
                else f"Bài nộp bị từ chối. Lý do: {review.reason or '-'}"
            )
        link = f"/documents/{doc.id}/analysis?workspaceId={doc.workspace_id}&tab=review"
        return await self._notifications.create_and_stage_notifications(
            session,
            recipient_ids=[doc.owner_id],
            workspace_id=doc.workspace_id,
            event_type="review.decided",
            title=title,
            body=body,
            link_path=link,
            metadata_json={
                "document_id": str(doc.id),
                "review_id": str(review.id),
                "decision": review.decision,
            },
            dedupe_prefix=f"review_decided:{review.id}",
        )

    async def bulk_queue_action(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        payload: BulkReviewRequest,
        ctx: RequestContext,
    ) -> tuple[BulkReviewResponse, ReviewPostCommitEffects]:
        """Execute safe bulk assign or bulk approve (strictly `pending_review`, unlocked)."""
        if len(payload.document_ids) > self._settings.review_bulk_max_items:
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="BULK_LIMIT_EXCEEDED",
                message="Số lượng bài nộp vượt quá giới hạn thao tác hàng loạt.",
                message_key="BULK_LIMIT_EXCEEDED",
            )
        if payload.action == "assign" and payload.assigned_reviewer_id is not None:
            valid = await self._repo.is_workspace_reviewer(
                session, scope=scope, user_id=payload.assigned_reviewer_id
            )
            if not valid:
                raise AppError(
                    status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                    code="INVALID_ASSIGNEE",
                    message="Người được phân công phải là kiểm duyệt viên của workspace này.",
                    message_key="INVALID_ASSIGNEE",
                )

        docs = await self._repo.list_documents_by_ids_scoped(
            session, scope=scope, document_ids=payload.document_ids, for_update=True
        )
        doc_map = {d.id: d for d in docs}
        now = datetime.now(UTC)
        succeeded: list[uuid.UUID] = []
        skipped: list[BulkReviewSkippedItem] = []
        plans: list[NotificationDispatchPlan] = []

        for doc_id in payload.document_ids:
            doc = doc_map.get(doc_id)
            if doc is None:
                skipped.append(BulkReviewSkippedItem(document_id=doc_id, reason_code="NOT_FOUND"))
                continue
            if payload.action == "assign":
                doc.assigned_reviewer_id = payload.assigned_reviewer_id
                succeeded.append(doc.id)
                continue

            skip_reason = self._check_bulk_approve_skip(doc, actor_id=scope.actor_id, now=now)
            if skip_reason is not None:
                skipped.append(BulkReviewSkippedItem(document_id=doc.id, reason_code=skip_reason))
                continue

            previous = doc.submission_status
            doc.submission_status = "approved"
            doc.review_locked_by = None
            doc.review_locked_until = None
            rev = await self._repo.create_review(
                session,
                review=Review(
                    document_id=doc.id,
                    document_version_id=doc.current_version_id,
                    workspace_id=doc.workspace_id,
                    reviewer_id=scope.actor_id,
                    decision="approved",
                    previous_status=previous,
                    resulting_status="approved",
                    reason=payload.reason,
                    is_admin_override=False,
                ),
            )
            plans.append(
                await self._stage_decision_notification(
                    session, doc=doc, review=rev, locale=ctx.locale
                )
            )
            succeeded.append(doc.id)

        await session.flush()
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type=f"review.bulk_{payload.action}",
                actor_user_id=scope.actor_id,
                resource_type="workspace",
                resource_id=scope.workspace_id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "succeeded_count": len(succeeded),
                    "skipped_count": len(skipped),
                },
            ),
        )
        reviewers = await self._repo.list_workspace_reviewer_ids(session, scope=scope)
        sse = SseBroadcastEvent(
            recipient_ids=tuple(reviewers),
            event_type="review.bulk_updated",
            data={
                "workspace_id": str(scope.workspace_id),
                "action": payload.action,
                "succeeded_ids": [str(i) for i in succeeded],
            },
        )
        return (
            BulkReviewResponse(action=payload.action, succeeded_ids=succeeded, skipped=skipped),
            ReviewPostCommitEffects(notifications=tuple(plans), sse_events=(sse,)),
        )

    @staticmethod
    def _check_bulk_approve_skip(
        doc: Document, *, actor_id: uuid.UUID, now: datetime
    ) -> str | None:
        if doc.is_final:
            return "SUBMISSION_FINALIZED"
        if doc.submission_status != "pending_review":
            return "NOT_PENDING_REVIEW"
        if (
            doc.review_locked_by is not None
            and doc.review_locked_by != actor_id
            and doc.review_locked_until is not None
            and doc.review_locked_until > now
        ):
            return "REVIEW_LOCKED"
        return None

    async def list_notes(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> ReviewNoteListResponse:
        """List document notes with mandatory isolation of `internal` notes from authors."""
        doc = await self._repo.get_document_scoped(session, scope=scope, document_id=document_id)
        if doc is None:
            raise _not_found("Không tìm thấy tài liệu.")

        include_internal = _is_reviewer_scope(scope)
        notes, rev_map = await self._repo.list_notes_for_document(
            session,
            scope=scope,
            document_id=doc.id,
            include_internal=include_internal,
        )
        user_ids = [n.author_id for n in notes]
        for revs in rev_map.values():
            user_ids.extend(r.actor_id for r in revs)
        names = await self._repo.load_user_names(session, user_ids=user_ids)
        roles = await self._repo.load_workspace_roles(session, scope=scope, user_ids=user_ids)
        items = [
            map_note_out(n, revisions=rev_map.get(n.id, []), names=names, roles=roles)
            for n in notes
        ]
        return ReviewNoteListResponse(items=items, total=len(items))

    async def create_note(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: ReviewNoteCreateRequest,
        ctx: RequestContext,
    ) -> tuple[ReviewNoteOut, ReviewPostCommitEffects]:
        """Create a positioned or general note, enforcing visibility & anchor bounds."""
        doc = await self._repo.get_document_scoped(session, scope=scope, document_id=document_id)
        if doc is None:
            raise _not_found("Không tìm thấy tài liệu.")

        is_reviewer = _is_reviewer_scope(scope)
        if payload.visibility == "internal" and not is_reviewer:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Tác giả không được phép tạo ghi chú nội bộ.",
                message_key="FORBIDDEN",
            )

        version_id = payload.document_version_id or doc.current_version_id
        anchor_json = await self._validate_and_serialize_anchor(
            session, scope=scope, doc=doc, version_id=version_id, payload=payload
        )
        note = await self._repo.create_note(
            session,
            note=ReviewNote(
                document_id=doc.id,
                document_version_id=version_id,
                workspace_id=doc.workspace_id,
                author_id=scope.actor_id,
                visibility=payload.visibility,
                anchor_type=payload.anchor_type,
                anchor_json=anchor_json,
                body=payload.body,
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="review.note_created",
                actor_user_id=scope.actor_id,
                resource_type="review_note",
                resource_id=note.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "document_id": str(doc.id),
                    "visibility": note.visibility,
                    "anchor_type": note.anchor_type,
                },
            ),
        )

        names = await self._repo.load_user_names(session, user_ids=[scope.actor_id])
        roles = await self._repo.load_workspace_roles(
            session, scope=scope, user_ids=[scope.actor_id]
        )
        note_out = map_note_out(note, revisions=[], names=names, roles=roles)
        effects = await self._stage_note_effects(
            session, scope=scope, doc=doc, note=note, locale=ctx.locale
        )
        return note_out, effects

    async def _validate_and_serialize_anchor(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        doc: Document,
        version_id: uuid.UUID | None,
        payload: ReviewNoteCreateRequest,
    ) -> dict[str, object] | None:
        if payload.anchor_type == "general":
            return None
        ver = None
        if version_id is not None:
            ver = await self._repo.get_version_scoped(
                session, scope=scope, document_id=doc.id, version_id=version_id
            )
            if ver is None:
                raise _not_found("Không tìm thấy phiên bản tài liệu để gắn ghi chú.")

        if payload.anchor_type == "image_bbox":
            if ver is not None and ver.media_kind != "image":
                raise AppError(
                    status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                    code="INVALID_ANCHOR_TYPE",
                    message="Tọa độ vùng ảnh chỉ áp dụng cho tài liệu dạng hình ảnh.",
                    message_key="INVALID_ANCHOR_TYPE",
                )
            assert payload.image_anchor is not None
            return cast(dict[str, object], payload.image_anchor.model_dump())

        assert payload.text_anchor is not None
        if ver is not None:
            raw_char_count = (ver.extracted_meta_json or {}).get("char_count")
            if isinstance(raw_char_count, int) and raw_char_count > 0:
                if payload.text_anchor.end > raw_char_count:
                    raise AppError(
                        status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                        code="INVALID_ANCHOR_BOUNDS",
                        message="Vị trí văn bản neo ghi chú vượt quá độ dài tài liệu.",
                        message_key="INVALID_ANCHOR_BOUNDS",
                    )
        return cast(dict[str, object], payload.text_anchor.model_dump(exclude_none=True))

    async def _stage_note_effects(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        doc: Document,
        note: ReviewNote,
        locale: str,
    ) -> ReviewPostCommitEffects:
        reviewers = await self._repo.list_workspace_reviewer_ids(session, scope=scope)
        # STRICT ISOLATION: internal notes NEVER notify or broadcast to the document author!
        if note.visibility == "internal":
            sse = SseBroadcastEvent(
                recipient_ids=tuple(reviewers),
                event_type="review.note_added",
                data={
                    "document_id": str(doc.id),
                    "note_id": str(note.id),
                    "visibility": "internal",
                },
            )
            return ReviewPostCommitEffects(sse_events=(sse,))

        lang = normalize_locale(locale) or DEFAULT_LOCALE
        if scope.actor_id == doc.owner_id:
            notify_ids = [uid for uid in reviewers if uid != scope.actor_id]
            title = (
                f"Author replied on: {doc.title}"
                if lang == "en"
                else f"Tác giả đã phản hồi ghi chú: {doc.title}"
            )
            body = (
                "The author added a visible note on their submission."
                if lang == "en"
                else "Tác giả đã thêm phản hồi mới trên bài nộp."
            )
        else:
            notify_ids = [doc.owner_id]
            title = (
                f"New reviewer note on: {doc.title}"
                if lang == "en"
                else f"Ghi chú kiểm duyệt mới: {doc.title}"
            )
            body = (
                "A reviewer left a visible annotation on your submission."
                if lang == "en"
                else "Kiểm duyệt viên đã để lại ghi chú mới trên bài nộp của bạn."
            )
        link = f"/documents/{doc.id}/analysis?workspaceId={doc.workspace_id}&tab=review"
        plan = await self._notifications.create_and_stage_notifications(
            session,
            recipient_ids=notify_ids,
            workspace_id=doc.workspace_id,
            event_type="review.note_added",
            title=title,
            body=body,
            link_path=link,
            metadata_json={"document_id": str(doc.id), "note_id": str(note.id)},
            dedupe_prefix=f"review_note:{note.id}",
        )
        sse_targets = tuple(dict.fromkeys([doc.owner_id, *reviewers]))
        sse = SseBroadcastEvent(
            recipient_ids=sse_targets,
            event_type="review.note_added",
            data={
                "document_id": str(doc.id),
                "note_id": str(note.id),
                "visibility": "author_visible",
            },
        )
        return ReviewPostCommitEffects(notifications=(plan,), sse_events=(sse,))

    async def update_note(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        note_id: uuid.UUID,
        payload: ReviewNoteUpdateRequest,
        ctx: RequestContext,
    ) -> ReviewNoteOut:
        """Edit an existing note body while preserving immutable revision history."""
        include_internal = _is_reviewer_scope(scope)
        note = await self._repo.get_note_scoped(
            session,
            scope=scope,
            note_id=note_id,
            include_internal=include_internal,
            for_update=True,
        )
        if note is None:
            raise _not_found("Không tìm thấy ghi chú.")
        if note.deleted_at is not None:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="NOTE_DELETED",
                message="Ghi chú đã bị xóa và không thể chỉnh sửa.",
                message_key="NOTE_DELETED",
            )
        if note.author_id != scope.actor_id and not (
            scope.is_workspace_owner and note.visibility == "internal"
        ):
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Bạn chỉ được chỉnh sửa ghi chú do chính mình tạo.",
                message_key="FORBIDDEN",
            )

        previous_body = note.body
        note.body = payload.body
        note.is_edited = True
        note.edited_at = datetime.now(UTC)
        await self._repo.create_note_revision(
            session,
            revision=ReviewNoteRevision(
                note_id=note.id,
                actor_id=scope.actor_id,
                action="edited",
                previous_body=previous_body,
                new_body=payload.body,
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="review.note_edited",
                actor_user_id=scope.actor_id,
                resource_type="review_note",
                resource_id=note.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"document_id": str(note.document_id)},
            ),
        )
        revs = await self._repo.list_note_revisions(session, note_id=note.id)
        user_ids = [note.author_id, *[r.actor_id for r in revs]]
        names = await self._repo.load_user_names(session, user_ids=user_ids)
        roles = await self._repo.load_workspace_roles(session, scope=scope, user_ids=user_ids)
        return map_note_out(note, revisions=revs, names=names, roles=roles)

    async def delete_note(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        note_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Soft-delete a note and record the deletion snapshot in `review_note_revisions`."""
        include_internal = _is_reviewer_scope(scope)
        note = await self._repo.get_note_scoped(
            session,
            scope=scope,
            note_id=note_id,
            include_internal=include_internal,
            for_update=True,
        )
        if note is None or note.deleted_at is not None:
            raise _not_found("Không tìm thấy ghi chú.")
        if note.author_id != scope.actor_id and not scope.is_workspace_owner:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Bạn không có quyền xóa ghi chú này.",
                message_key="FORBIDDEN",
            )

        note.deleted_at = datetime.now(UTC)
        note.deleted_by = scope.actor_id
        await self._repo.create_note_revision(
            session,
            revision=ReviewNoteRevision(
                note_id=note.id,
                actor_id=scope.actor_id,
                action="deleted",
                previous_body=note.body,
                new_body=None,
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="review.note_deleted",
                actor_user_id=scope.actor_id,
                resource_type="review_note",
                resource_id=note.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"document_id": str(note.document_id)},
            ),
        )

    async def list_templates(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        locale: str,
    ) -> ReviewNoteTemplateListResponse:
        """Return custom workspace templates combined with localized built-in presets."""
        assert scope.workspace_id is not None
        custom = await self._repo.list_templates(session, scope=scope)
        lang = normalize_locale(locale) or DEFAULT_LOCALE
        builtins = [
            ReviewNoteTemplateOut(
                id=uuid.uuid5(_TEMPLATE_NS, f"{scope.workspace_id}:{slug}"),
                workspace_id=scope.workspace_id,
                title=title,
                body=body,
                default_visibility=vis,
                is_builtin=True,
            )
            for slug, title, body, vis in _BUILTIN_TEMPLATES[lang]
        ]
        custom_out = [
            ReviewNoteTemplateOut(
                id=t.id,
                workspace_id=t.workspace_id,
                title=t.title,
                body=t.body,
                default_visibility=cast(NoteVisibilityLiteral, t.default_visibility),
                is_builtin=False,
                created_by=t.created_by,
                created_at=t.created_at,
            )
            for t in custom
        ]
        return ReviewNoteTemplateListResponse(items=[*custom_out, *builtins])

    async def create_template(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        payload: ReviewNoteTemplateCreateRequest,
    ) -> ReviewNoteTemplateOut:
        """Create a custom canned feedback template inside `scope.workspace_id`."""
        assert scope.workspace_id is not None
        if await self._repo.template_title_exists(session, scope=scope, title=payload.title):
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="TEMPLATE_DUPLICATE",
                message="Tiêu đề mẫu phản hồi đã tồn tại trong workspace này.",
                message_key="TEMPLATE_DUPLICATE",
            )
        tpl = await self._repo.create_template(
            session,
            template=ReviewNoteTemplate(
                workspace_id=scope.workspace_id,
                created_by=scope.actor_id,
                title=payload.title,
                body=payload.body,
                default_visibility=payload.default_visibility,
            ),
        )
        return ReviewNoteTemplateOut(
            id=tpl.id,
            workspace_id=tpl.workspace_id,
            title=tpl.title,
            body=tpl.body,
            default_visibility=cast(NoteVisibilityLiteral, tpl.default_visibility),
            is_builtin=False,
            created_by=tpl.created_by,
            created_at=tpl.created_at,
        )

    async def delete_template(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        template_id: uuid.UUID,
    ) -> None:
        """Delete a workspace canned feedback template."""
        tpl = await self._repo.get_template_scoped(session, scope=scope, template_id=template_id)
        if tpl is None:
            raise _not_found("Không tìm thấy mẫu phản hồi.")
        await self._repo.delete_template(session, template=tpl)

    async def admin_override_submission(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: AdminSubmissionOverrideRequest,
        ctx: RequestContext,
    ) -> tuple[DocumentReviewSummaryOut, ReviewPostCommitEffects]:
        """System-admin emergency override for locked/finalized submissions with strict audit."""
        if scope.system_role != "admin":
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Chỉ quản trị viên hệ thống mới được phép ghi đè bài nộp.",
                message_key="FORBIDDEN",
            )
        doc = await self._repo.get_document_for_admin_override(
            session, scope=scope, document_id=document_id, for_update=True
        )
        if doc is None:
            raise _not_found("Không tìm thấy tài liệu.")

        before = _doc_snapshot(doc)
        previous_status = doc.submission_status
        doc.submission_status = payload.target_status
        doc.is_final = payload.is_final
        doc.review_locked_by = None
        doc.review_locked_until = None

        if payload.target_status in ("approved", "rejected"):
            await self._repo.create_review(
                session,
                review=Review(
                    document_id=doc.id,
                    document_version_id=doc.current_version_id,
                    workspace_id=doc.workspace_id,
                    reviewer_id=scope.actor_id,
                    decision=payload.target_status,
                    previous_status=previous_status,
                    resulting_status=payload.target_status,
                    reason=payload.reason,
                    is_admin_override=True,
                ),
            )
        await session.flush()

        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="admin.submission.override",
                actor_user_id=scope.actor_id,
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "reason": payload.reason,
                    "before": before,
                    "after": _doc_snapshot(doc),
                },
            ),
        )

        ws_scope = AccessScope(
            actor_id=scope.actor_id,
            system_role="admin",
            workspace_id=doc.workspace_id,
            owner_only=False,
        )
        lang = normalize_locale(ctx.locale) or DEFAULT_LOCALE
        title = (
            f"Admin updated submission status: {doc.title}"
            if lang == "en"
            else f"Quản trị viên đã cập nhật trạng thái bài nộp: {doc.title}"
        )
        body = (
            f"New status: {doc.submission_status}. Reason: {payload.reason}"
            if lang == "en"
            else f"Trạng thái mới: {doc.submission_status}. Lý do: {payload.reason}"
        )
        plan = await self._notifications.create_and_stage_notifications(
            session,
            recipient_ids=[doc.owner_id],
            workspace_id=doc.workspace_id,
            event_type="admin.submission_override",
            title=title,
            body=body,
            link_path=f"/documents/{doc.id}/analysis?workspaceId={doc.workspace_id}&tab=review",
            metadata_json={"document_id": str(doc.id), "target_status": doc.submission_status},
        )
        reviewers = await self._repo.list_workspace_reviewer_ids(session, scope=ws_scope)
        sse = SseBroadcastEvent(
            recipient_ids=tuple(dict.fromkeys([doc.owner_id, *reviewers])),
            event_type="review.decided",
            data={
                "document_id": str(doc.id),
                "workspace_id": str(doc.workspace_id),
                "submission_status": doc.submission_status,
                "is_final": doc.is_final,
                "is_admin_override": True,
            },
        )
        summary = await self.get_document_review_summary(
            session, scope=ws_scope, document_id=doc.id
        )
        return summary, ReviewPostCommitEffects(notifications=(plan,), sse_events=(sse,))
