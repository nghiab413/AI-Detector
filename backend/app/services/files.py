"""Owner-scoped file lifecycle service (HTTP-agnostic, delegates SQL to repositories)."""

import re
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.rate_limit import AuthRateLimiter
from app.models.file import FileRecord
from app.models.user import User
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.file_repository import FileRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.file import (
    MAX_DOC_BYTES,
    MAX_IMAGE_BYTES,
    FileCategory,
    FileDownloadUrlResponse,
    FileOut,
    FileStatus,
    PaginatedFiles,
    PresignUploadRequest,
    PresignUploadResponse,
    UpdateFileDisclosureRequest,
    category_for_mime,
)
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.queue import JobQueueService
from app.services.storage import StorageService

_BIDI_AND_CONTROL_CHARS = frozenset(
    {
        "\u200e",
        "\u200f",
        "\u202a",
        "\u202b",
        "\u202c",
        "\u202d",
        "\u202e",
        "\u2066",
        "\u2067",
        "\u2068",
        "\u2069",
        "\ufeff",
    }
)
_WHITESPACE_COLLAPSE = re.compile(r"\s+")
_MAX_FILENAME_LEN = 180
_NOT_FOUND_MSG = "Không tìm thấy tài nguyên."


def sanitize_filename(raw_name: str) -> str:
    """Strip path traversal, null/control/bidi-override chars, and bound display filename."""
    normalized = raw_name.replace("\\", "/")
    basename = normalized.rsplit("/", maxsplit=1)[-1]
    cleaned_chars: list[str] = []
    for ch in basename:
        if ch in _BIDI_AND_CONTROL_CHARS:
            continue
        cat = unicodedata.category(ch)
        if cat.startswith("C"):
            continue
        cleaned_chars.append(ch)
    cleaned = _WHITESPACE_COLLAPSE.sub(" ", "".join(cleaned_chars)).strip(" .")
    if not cleaned:
        return "unnamed"
    return cleaned[:_MAX_FILENAME_LEN]


class FileService:
    """Manages user-owned files with strict owner_id isolation (IDOR -> 404)."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: StorageService,
        rate_limiter: AuthRateLimiter,
        audit: AuditService,
        queue: JobQueueService | None = None,
        file_repo: FileRepository | None = None,
        analysis_repo: AnalysisRepository | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._rate_limiter = rate_limiter
        self._audit = audit
        self._queue = queue
        self._files = file_repo or FileRepository()
        self._analyses = analysis_repo or AnalysisRepository()

    async def _enforce_user_limit(self, *, namespace: str, user_id: uuid.UUID) -> None:
        result = await self._rate_limiter.check_rate_limit(
            namespace=namespace,
            identifier=str(user_id),
            limit=self._settings.files_presign_rate_limit,
            window_seconds=self._settings.files_rate_window_seconds,
        )
        if not result.allowed:
            raise AppError(
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Quá nhiều yêu cầu tải tệp, vui lòng thử lại sau.",
                headers={"Retry-After": str(result.retry_after_seconds)},
            )

    async def _enforce_quota(
        self, session: AsyncSession, *, user_id: uuid.UUID, incoming_size: int
    ) -> None:
        current_count, current_bytes = await self._files.get_usage_stats(session, owner_id=user_id)
        if current_count >= self._settings.user_max_files:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="QUOTA_EXCEEDED",
                message="Bạn đã đạt giới hạn số lượng tệp lưu trữ cho phép.",
            )
        if current_bytes + incoming_size > self._settings.user_max_storage_bytes:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="QUOTA_EXCEEDED",
                message="Dung lượng lưu trữ vượt quá hạn mức tài khoản.",
            )

    async def _get_owned_file(
        self,
        session: AsyncSession,
        *,
        file_id: uuid.UUID,
        owner_id: uuid.UUID,
        for_update: bool = False,
    ) -> FileRecord:
        record = await self._files.get_by_id_scoped(
            session, file_id=file_id, owner_id=owner_id, for_update=for_update
        )
        if record is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        return record

    async def presign_upload(
        self,
        session: AsyncSession,
        *,
        user: User,
        payload: PresignUploadRequest,
    ) -> PresignUploadResponse:
        """Validate quota, create pending record with server-generated key, return presigned PUT."""
        await self._enforce_user_limit(namespace="files_presign", user_id=user.id)
        await self._enforce_quota(session, user_id=user.id, incoming_size=payload.size_bytes)

        now = datetime.now(UTC)
        object_key = f"users/{user.id}/{uuid.uuid4()}"
        disclosed_at = now if payload.ai_disclosure_level is not None else None
        record = FileRecord(
            owner_id=user.id,
            object_key=object_key,
            original_filename=sanitize_filename(payload.filename),
            declared_mime=payload.content_type,
            file_category=category_for_mime(payload.content_type),
            declared_size=payload.size_bytes,
            status="pending",
            ai_disclosure_level=payload.ai_disclosure_level,
            ai_disclosure_tools=payload.ai_disclosure_tools,
            ai_disclosure_note=payload.ai_disclosure_note,
            ai_disclosed_at=disclosed_at,
            expires_at=now + timedelta(days=self._settings.file_ttl_days),
        )
        await self._files.add(session, record)

        presigned = self._storage.create_presigned_put(
            object_key=object_key,
            content_type=payload.content_type,
            content_length=payload.size_bytes,
        )
        return PresignUploadResponse(
            file_id=record.id,
            upload_url=presigned.url,
            method="PUT",
            headers=presigned.headers,
            expires_at=presigned.expires_at,
        )

    async def complete_upload(
        self,
        session: AsyncSession,
        *,
        user: User,
        file_id: uuid.UUID,
        ctx: RequestContext,
    ) -> tuple[FileOut, bool]:
        """Verify uploaded object via HEAD under row lock; return `(file_out, should_enqueue)`."""
        record = await self._get_owned_file(
            session, file_id=file_id, owner_id=user.id, for_update=True
        )
        if record.status in ("uploaded", "validating", "ready"):
            return FileOut.model_validate(record), False
        if record.status == "rejected":
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="BAD_REQUEST",
                message="Tệp đã bị từ chối và không thể xác nhận lại.",
            )

        head = await self._storage.head_object(record.object_key)
        if head is None:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="UPLOAD_INCOMPLETE",
                message="Tệp chưa được tải lên kho lưu trữ.",
            )

        max_allowed = MAX_IMAGE_BYTES if record.file_category == "image" else MAX_DOC_BYTES
        if head.size <= 0 or head.size != record.declared_size or head.size > max_allowed:
            await self._storage.delete_object(record.object_key)
            record.status = "rejected"
            record.reject_reason = "Kích thước tệp tải lên không khớp với khai báo."
            await self._audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=user.id,
                    event_type="file.rejected",
                    resource_type="file",
                    resource_id=record.id,
                    outcome="blocked",
                    request_id=ctx.request_id,
                    ip_address=ctx.ip_address,
                    metadata={"reason": "size_mismatch"},
                ),
            )
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="BAD_REQUEST",
                message="Kích thước tệp tải lên không hợp lệ hoặc không khớp khai báo.",
            )

        record.actual_size = head.size
        record.etag = head.etag
        record.status = "uploaded"
        return FileOut.model_validate(record), True

    async def enqueue_validation(self, file_id: uuid.UUID) -> None:
        """Enqueue background file validation job after caller transaction commits."""
        if self._queue is not None:
            await self._queue.enqueue_file_validation(str(file_id))

    async def list_files(
        self,
        session: AsyncSession,
        *,
        user: User,
        file_status: FileStatus | None = None,
        file_category: FileCategory | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedFiles:
        """List files belonging strictly to current user."""
        rows, total = await self._files.list_scoped(
            session,
            owner_id=user.id,
            file_status=file_status,
            file_category=file_category,
            limit=limit,
            offset=offset,
        )
        return PaginatedFiles(
            items=[FileOut.model_validate(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_file(self, session: AsyncSession, *, user: User, file_id: uuid.UUID) -> FileOut:
        """Return metadata for an owned file (404 if absent or owned by another user)."""
        record = await self._get_owned_file(session, file_id=file_id, owner_id=user.id)
        return FileOut.model_validate(record)

    async def get_download_url(
        self, session: AsyncSession, *, user: User, file_id: uuid.UUID
    ) -> FileDownloadUrlResponse:
        """Issue a short-lived presigned GET (attachment) after verifying owner_id."""
        record = await self._get_owned_file(session, file_id=file_id, owner_id=user.id)
        if record.status not in ("uploaded", "validating", "ready"):
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="FILE_NOT_READY",
                message="Tệp chưa sẵn sàng để tải xuống.",
            )
        presigned = self._storage.create_presigned_get(
            object_key=record.object_key,
            download_filename=record.original_filename,
            content_type=record.detected_mime or record.declared_mime,
        )
        return FileDownloadUrlResponse(download_url=presigned.url, expires_at=presigned.expires_at)

    async def update_disclosure(
        self,
        session: AsyncSession,
        *,
        user: User,
        file_id: uuid.UUID,
        payload: UpdateFileDisclosureRequest,
        ctx: RequestContext,
    ) -> FileOut:
        """Declare or update AI usage transparency disclosure on an owned file."""
        record = await self._get_owned_file(
            session, file_id=file_id, owner_id=user.id, for_update=True
        )
        old_level = record.ai_disclosure_level
        record.ai_disclosure_level = payload.ai_disclosure_level
        record.ai_disclosure_tools = payload.ai_disclosure_tools
        record.ai_disclosure_note = payload.ai_disclosure_note
        record.ai_disclosed_at = datetime.now(UTC)

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="file.disclosure_updated",
                resource_type="file",
                resource_id=record.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "old_level": old_level,
                    "new_level": record.ai_disclosure_level,
                },
            ),
        )
        return FileOut.model_validate(record)

    async def delete_file(
        self,
        session: AsyncSession,
        *,
        user: User,
        file_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Delete an owned file, all derived analysis overlays in RustFS, and DB rows."""
        record = await self._get_owned_file(
            session, file_id=file_id, owner_id=user.id, for_update=True
        )
        linked_analyses = await self._analyses.list_for_file_scoped(
            session, file_id=record.id, owner_id=user.id
        )
        for analysis in linked_analyses:
            derived_prefix = f"users/{user.id}/derived/{analysis.id}/"
            await self._storage.delete_prefix(derived_prefix)
            for entry in analysis.derived_artifacts or []:
                key = entry.get("object_key") if isinstance(entry, dict) else None
                if isinstance(key, str) and key.startswith(derived_prefix):
                    await self._storage.delete_object(key)

        await self._storage.delete_object(record.object_key)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="file.deleted",
                resource_type="file",
                resource_id=record.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
            ),
        )
        await self._files.delete(session, record)
