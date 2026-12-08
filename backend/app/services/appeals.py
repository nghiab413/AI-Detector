"""Layer 3: HTTP-agnostic Appeals, Evidence Attachments & Final Resolution service."""

import uuid
from datetime import UTC, datetime
from http import HTTPStatus
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.i18n import DEFAULT_LOCALE, normalize_locale
from app.core.policy import AccessScope
from app.core.sanitize import sanitize_filename
from app.models.document import Document
from app.models.review import Appeal, AppealAttachment
from app.repositories.review_repository import ReviewRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.review import (
    AppealAttachmentDownloadResponse,
    AppealAttachmentOut,
    AppealAttachmentPresignRequest,
    AppealAttachmentPresignResponse,
    AppealCreateRequest,
    AppealOut,
    AppealResolveRequest,
    AppealStatusLiteral,
    AttachmentUploadStatusLiteral,
)
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.notifications import NotificationService
from app.services.reviews import (
    QueuedWorkerTask,
    ReviewPostCommitEffects,
    SseBroadcastEvent,
    compute_appeal_eligibility,
)
from app.services.storage import StorageService


def map_attachment_out(row: AppealAttachment) -> AppealAttachmentOut:
    """Convert `AppealAttachment` ORM row to public DTO (omitting internal `object_key`)."""
    return AppealAttachmentOut(
        id=row.id,
        appeal_id=row.appeal_id,
        original_filename=row.original_filename,
        mime_type=row.mime_type,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        upload_status=cast(AttachmentUploadStatusLiteral, row.upload_status),
        validation_error=row.validation_error,
        created_at=row.created_at,
    )


def map_appeal_out(
    row: Appeal,
    *,
    attachments: list[AppealAttachment],
    names: dict[uuid.UUID, str],
) -> AppealOut:
    """Convert `Appeal` + attachments into public DTO."""
    return AppealOut(
        id=row.id,
        document_id=row.document_id,
        workspace_id=row.workspace_id,
        review_id=row.review_id,
        author_id=row.author_id,
        author_name=names.get(row.author_id),
        reason=row.reason,
        status=cast(AppealStatusLiteral, row.status),
        resolved_by=row.resolved_by,
        resolved_by_name=names.get(row.resolved_by) if row.resolved_by else None,
        resolution_note=row.resolution_note,
        resolved_at=row.resolved_at,
        created_at=row.created_at,
        attachments=[map_attachment_out(a) for a in attachments],
    )


def _not_found(msg: str = "Không tìm thấy tài nguyên.") -> AppError:
    return AppError(
        status_code=HTTPStatus.NOT_FOUND,
        code="RESOURCE_NOT_FOUND",
        message=msg,
        message_key="RESOURCE_NOT_FOUND",
    )


def _raise_eligibility_error(reason_code: str) -> None:
    messages: dict[str, tuple[HTTPStatus, str]] = {
        "NOT_DOCUMENT_OWNER": (
            HTTPStatus.NOT_FOUND,
            "Không tìm thấy tài liệu.",
        ),
        "SUBMISSION_FINALIZED": (
            HTTPStatus.CONFLICT,
            "Bài nộp đã khóa kết quả cuối cùng và không thể khiếu nại thêm.",
        ),
        "APPEAL_ALREADY_OPEN": (
            HTTPStatus.CONFLICT,
            "Bài nộp này đang có một yêu cầu khiếu nại chờ xử lý.",
        ),
        "APPEAL_NOT_ALLOWED": (
            HTTPStatus.CONFLICT,
            "Chỉ bài nộp đang ở trạng thái bị từ chối mới có thể khiếu nại.",
        ),
        "APPEALS_DISABLED": (
            HTTPStatus.CONFLICT,
            "Đợt nộp này không bật tính năng khiếu nại.",
        ),
        "APPEAL_WINDOW_EXPIRED": (
            HTTPStatus.CONFLICT,
            "Đã quá thời hạn gửi khiếu nại cho quyết định kiểm duyệt này.",
        ),
        "APPEAL_LIMIT_REACHED": (
            HTTPStatus.CONFLICT,
            "Đã đạt giới hạn số lần khiếu nại cho quyết định kiểm duyệt này.",
        ),
    }
    status_code, msg = messages.get(
        reason_code,
        (HTTPStatus.CONFLICT, "Không thể tạo yêu cầu khiếu nại cho bài nộp này."),
    )
    code = "RESOURCE_NOT_FOUND" if status_code == HTTPStatus.NOT_FOUND else reason_code
    raise AppError(status_code=status_code, code=code, message=msg, message_key=code)


class AppealService:
    """Business logic for author appeals, presigned evidence attachments, and final resolution."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: StorageService,
        audit: AuditService,
        notifications: NotificationService,
        repo: ReviewRepository | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._audit = audit
        self._notifications = notifications
        self._repo = repo or ReviewRepository()

    async def create_appeal(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: AppealCreateRequest,
        ctx: RequestContext,
    ) -> tuple[AppealOut, ReviewPostCommitEffects]:
        """Submit an author appeal on a rejected submission within the campaign window."""
        doc = await self._repo.get_document_scoped(
            session, scope=scope, document_id=document_id, for_update=True
        )
        if doc is None:
            raise _not_found("Không tìm thấy tài liệu.")

        appeal_window = 7
        if doc.campaign_id is not None:
            camp = await self._repo.get_campaign_scoped(
                session, scope=scope, campaign_id=doc.campaign_id
            )
            if camp is not None:
                appeal_window = int(camp.appeal_window_days)

        latest_rejected = await self._repo.get_latest_rejected_review(
            session, scope=scope, document_id=doc.id
        )
        existing_count = (
            await self._repo.count_appeals_for_review(
                session, scope=scope, review_id=latest_rejected.id
            )
            if latest_rejected is not None
            else 0
        )
        has_open = await self._repo.has_open_appeal(session, scope=scope, document_id=doc.id)
        elig = compute_appeal_eligibility(
            doc=doc,
            actor_id=scope.actor_id,
            latest_rejected=latest_rejected,
            existing_appeal_count=existing_count,
            has_open_appeal=has_open,
            appeal_window_days=appeal_window,
            max_appeals_per_review=self._settings.max_appeals_per_review,
            now=datetime.now(UTC),
        )
        if not elig.can_appeal:
            _raise_eligibility_error(elig.reason_code or "APPEAL_NOT_ALLOWED")

        assert latest_rejected is not None
        before = {"submission_status": doc.submission_status, "is_final": doc.is_final}
        doc.submission_status = "appealed"
        appeal = await self._repo.create_appeal(
            session,
            appeal=Appeal(
                document_id=doc.id,
                workspace_id=doc.workspace_id,
                review_id=latest_rejected.id,
                author_id=scope.actor_id,
                reason=payload.reason,
                status="open",
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="appeal.submitted",
                actor_user_id=scope.actor_id,
                resource_type="appeal",
                resource_id=appeal.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "document_id": str(doc.id),
                    "review_id": str(latest_rejected.id),
                    "before": before,
                    "after": {"submission_status": doc.submission_status, "is_final": doc.is_final},
                },
            ),
        )

        reviewers = await self._repo.list_workspace_reviewer_ids(session, scope=scope)
        lang = normalize_locale(ctx.locale) or DEFAULT_LOCALE
        title = (
            f"New appeal submitted: {doc.title}"
            if lang == "en"
            else f"Có khiếu nại mới cần xem xét: {doc.title}"
        )
        body = (
            "An author submitted an appeal against a rejected submission."
            if lang == "en"
            else "Tác giả đã gửi yêu cầu khiếu nại đối với bài nộp bị từ chối."
        )
        plan = await self._notifications.create_and_stage_notifications(
            session,
            recipient_ids=reviewers,
            workspace_id=doc.workspace_id,
            event_type="appeal.submitted",
            title=title,
            body=body,
            link_path=f"/documents/{doc.id}/analysis?workspaceId={doc.workspace_id}&tab=review",
            metadata_json={"document_id": str(doc.id), "appeal_id": str(appeal.id)},
            dedupe_prefix=f"appeal_submitted:{appeal.id}",
        )
        sse = SseBroadcastEvent(
            recipient_ids=tuple(dict.fromkeys([doc.owner_id, *reviewers])),
            event_type="appeal.submitted",
            data={
                "document_id": str(doc.id),
                "workspace_id": str(doc.workspace_id),
                "appeal_id": str(appeal.id),
                "submission_status": doc.submission_status,
            },
        )
        names = await self._repo.load_user_names(session, user_ids=[scope.actor_id])
        return (
            map_appeal_out(appeal, attachments=[], names=names),
            ReviewPostCommitEffects(notifications=(plan,), sse_events=(sse,)),
        )

    async def presign_attachment(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
        payload: AppealAttachmentPresignRequest,
    ) -> AppealAttachmentPresignResponse:
        """Issue a short-lived presigned PUT URL for an open appeal's evidence file."""
        appeal = await self._repo.get_appeal_scoped(
            session, scope=scope, appeal_id=appeal_id, for_update=True
        )
        if appeal is None:
            raise _not_found("Không tìm thấy khiếu nại.")
        if appeal.status != "open":
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="APPEAL_CLOSED",
                message="Khiếu nại đã được giải quyết và không thể thêm tệp minh chứng.",
                message_key="APPEAL_CLOSED",
            )
        if payload.size_bytes > self._settings.appeal_attachment_max_bytes:
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="FILE_TOO_LARGE",
                message="Tệp minh chứng vượt quá giới hạn 20 MB.",
                message_key="FILE_TOO_LARGE",
            )
        current_count = await self._repo.count_appeal_attachments(
            session, scope=scope, appeal_id=appeal.id
        )
        if current_count >= self._settings.appeal_max_attachments:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="APPEAL_ATTACHMENT_LIMIT",
                message="Mỗi khiếu nại chỉ được đính kèm tối đa 5 tệp minh chứng.",
                message_key="APPEAL_ATTACHMENT_LIMIT",
            )

        att_id = uuid.uuid4()
        safe_name = sanitize_filename(payload.filename)
        object_key = f"workspaces/{appeal.workspace_id}/appeals/{appeal.id}/{att_id}"
        presigned = self._storage.create_presigned_put(
            object_key=object_key,
            content_type=payload.content_type,
            content_length=payload.size_bytes,
            expires_in=self._settings.presign_put_ttl_seconds,
        )
        attachment = await self._repo.create_attachment(
            session,
            attachment=AppealAttachment(
                id=att_id,
                appeal_id=appeal.id,
                workspace_id=appeal.workspace_id,
                object_key=object_key,
                original_filename=safe_name,
                mime_type=payload.content_type,
                size_bytes=payload.size_bytes,
                upload_status="pending",
                created_by=scope.actor_id,
            ),
        )
        return AppealAttachmentPresignResponse(
            attachment=map_attachment_out(attachment),
            upload_url=presigned.url,
            headers=presigned.headers,
            expires_at=presigned.expires_at,
        )

    async def complete_attachment(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
        attachment_id: uuid.UUID,
    ) -> tuple[AppealAttachmentOut, ReviewPostCommitEffects]:
        """Confirm S3 upload presence and enqueue worker magic-bytes/SHA-256 validation."""
        appeal = await self._repo.get_appeal_scoped(session, scope=scope, appeal_id=appeal_id)
        if appeal is None:
            raise _not_found("Không tìm thấy khiếu nại.")
        if appeal.status != "open":
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="APPEAL_CLOSED",
                message="Khiếu nại đã đóng.",
                message_key="APPEAL_CLOSED",
            )
        attachment = await self._repo.get_attachment_scoped(
            session,
            scope=scope,
            appeal_id=appeal.id,
            attachment_id=attachment_id,
            for_update=True,
        )
        if attachment is None:
            raise _not_found("Không tìm thấy tệp minh chứng.")

        head = await self._storage.head_object(attachment.object_key)
        if head is None:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="UPLOAD_NOT_FOUND",
                message="Tệp minh chứng chưa được tải lên kho lưu trữ.",
                message_key="UPLOAD_NOT_FOUND",
            )
        if head.size <= 0 or head.size > self._settings.appeal_attachment_max_bytes:
            await self._storage.delete_object(attachment.object_key)
            attachment.upload_status = "failed"
            attachment.validation_error = "Kích thước tệp không hợp lệ."
            await session.flush()
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="FILE_TOO_LARGE",
                message="Kích thước tệp minh chứng vượt quá giới hạn cho phép.",
                message_key="FILE_TOO_LARGE",
            )
        attachment.size_bytes = head.size
        await session.flush()

        task = QueuedWorkerTask(
            job_type="validate_appeal_attachment_job",
            args=(str(attachment.id),),
            queue="default",
            job_id=f"appeal_att:{attachment.id}",
        )
        return map_attachment_out(attachment), ReviewPostCommitEffects(worker_tasks=(task,))

    async def get_attachment_download_url(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
        attachment_id: uuid.UUID,
    ) -> AppealAttachmentDownloadResponse:
        """Issue a short-lived presigned GET URL strictly for validated appeal evidence."""
        appeal = await self._repo.get_appeal_scoped(session, scope=scope, appeal_id=appeal_id)
        if appeal is None:
            raise _not_found("Không tìm thấy khiếu nại.")
        attachment = await self._repo.get_attachment_scoped(
            session, scope=scope, appeal_id=appeal.id, attachment_id=attachment_id
        )
        if attachment is None:
            raise _not_found("Không tìm thấy tệp minh chứng.")
        if attachment.upload_status != "validated":
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="ATTACHMENT_NOT_VALIDATED",
                message="Tệp minh chứng chưa hoàn tất xác thực an toàn.",
                message_key="ATTACHMENT_NOT_VALIDATED",
            )

        presigned = self._storage.create_presigned_get(
            object_key=attachment.object_key,
            download_filename=attachment.original_filename,
            content_type=attachment.mime_type,
            expires_in=self._settings.presign_get_ttl_seconds,
        )
        return AppealAttachmentDownloadResponse(
            attachment_id=attachment.id,
            download_url=presigned.url,
            expires_at=presigned.expires_at,
        )

    async def resolve_appeal(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
        payload: AppealResolveRequest,
        ctx: RequestContext,
    ) -> tuple[AppealOut, ReviewPostCommitEffects]:
        """Resolve an open appeal (`upheld` | `overturned`) and lock `documents.is_final=true`."""
        appeal = await self._repo.get_appeal_scoped(
            session, scope=scope, appeal_id=appeal_id, for_update=True
        )
        if appeal is None:
            raise _not_found("Không tìm thấy khiếu nại.")
        if appeal.status != "open":
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="APPEAL_ALREADY_RESOLVED",
                message="Khiếu nại này đã được giải quyết trước đó.",
                message_key="APPEAL_ALREADY_RESOLVED",
            )

        doc = await self._repo.get_document_scoped(
            session, scope=scope, document_id=appeal.document_id, for_update=True
        )
        if doc is None:
            raise _not_found("Không tìm thấy tài liệu.")
        if doc.is_final:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="SUBMISSION_FINALIZED",
                message="Bài nộp đã khóa kết quả cuối cùng.",
                message_key="SUBMISSION_FINALIZED",
            )

        before = self._resolution_snapshot(doc, appeal)
        now = datetime.now(UTC)
        appeal.status = payload.decision
        appeal.resolved_by = scope.actor_id
        appeal.resolution_note = payload.resolution_note
        appeal.resolved_at = now

        doc.submission_status = "approved" if payload.decision == "overturned" else "rejected"
        doc.is_final = True
        doc.review_locked_by = None
        doc.review_locked_until = None
        await session.flush()

        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="appeal.resolved",
                actor_user_id=scope.actor_id,
                resource_type="appeal",
                resource_id=appeal.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "document_id": str(doc.id),
                    "decision": payload.decision,
                    "before": before,
                    "after": self._resolution_snapshot(doc, appeal),
                },
            ),
        )

        lang = normalize_locale(ctx.locale) or DEFAULT_LOCALE
        overturned = payload.decision == "overturned"
        if lang == "en":
            title = (
                f"Appeal overturned (Approved — Final): {doc.title}"
                if overturned
                else f"Appeal upheld (Rejected — Final): {doc.title}"
            )
            body = f"Final decision: {doc.submission_status}. Note: {payload.resolution_note}"
        else:
            title = (
                f"Khiếu nại được chấp nhận (Đã duyệt — Cuối cùng): {doc.title}"
                if overturned
                else f"Khiếu nại không được chấp nhận (Giữ nguyên — Cuối cùng): {doc.title}"
            )
            body = (
                f"Kết luận cuối cùng: {doc.submission_status}. Ghi chú: {payload.resolution_note}"
            )
        plan = await self._notifications.create_and_stage_notifications(
            session,
            recipient_ids=[appeal.author_id],
            workspace_id=doc.workspace_id,
            event_type="appeal.resolved",
            title=title,
            body=body,
            link_path=f"/documents/{doc.id}/analysis?workspaceId={doc.workspace_id}&tab=review",
            metadata_json={
                "document_id": str(doc.id),
                "appeal_id": str(appeal.id),
                "decision": payload.decision,
                "is_final": True,
            },
            dedupe_prefix=f"appeal_resolved:{appeal.id}",
        )
        reviewers = await self._repo.list_workspace_reviewer_ids(session, scope=scope)
        sse = SseBroadcastEvent(
            recipient_ids=tuple(dict.fromkeys([appeal.author_id, *reviewers])),
            event_type="appeal.resolved",
            data={
                "document_id": str(doc.id),
                "workspace_id": str(doc.workspace_id),
                "appeal_id": str(appeal.id),
                "decision": payload.decision,
                "submission_status": doc.submission_status,
                "is_final": True,
            },
        )
        atts = await self._repo.list_attachments_for_appeal(
            session, scope=scope, appeal_id=appeal.id
        )
        names = await self._repo.load_user_names(
            session, user_ids=[appeal.author_id, scope.actor_id]
        )
        return (
            map_appeal_out(appeal, attachments=atts, names=names),
            ReviewPostCommitEffects(notifications=(plan,), sse_events=(sse,)),
        )

    @staticmethod
    def _resolution_snapshot(doc: Document, appeal: Appeal) -> dict[str, object]:
        return {
            "submission_status": doc.submission_status,
            "is_final": doc.is_final,
            "appeal_status": appeal.status,
        }
