"""Owner-scoped file lifecycle service (presign, complete, list, download, delete, quotas)."""

import re
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.rate_limit import AuthRateLimiter
from app.models.analysis import Analysis
from app.models.file import FileRecord
from app.models.user import User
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
    # Take only the final path segment across both POSIX and Windows separators.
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
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._rate_limiter = rate_limiter
        self._audit = audit
        self._queue = queue

    async def _enforce_user_limit(self, *, namespace: str, user_id: uuid.UUID) -> None:
        result = await self._rate_limiter.check_rate_limit(
            namespace=namespace,
            identifier=str(user_id),
            limit=self._settings.files_presign_rate_limit,
            window_seconds=self._settings.files_rate_window_seconds,
        )
        if not result.allowed:
            raise AppError(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Quá nhiều yêu cầu tải tệp, vui lòng thử lại sau.",
                headers={"Retry-After": str(result.retry_after_seconds)},
            )

    async def _enforce_quota(
        self, session: AsyncSession, *, user_id: uuid.UUID, incoming_size: int
    ) -> None:
        size_expr = func.coalesce(FileRecord.actual_size, FileRecord.declared_size)
        stmt = select(
            func.count(FileRecord.id),
            func.coalesce(func.sum(size_expr), 0),
        ).where(FileRecord.owner_id == user_id, FileRecord.status != "rejected")
        row = (await session.execute(stmt)).one()
        current_count = int(row[0])
        current_bytes = int(row[1])

        if current_count >= self._settings.user_max_files:
            raise AppError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="QUOTA_EXCEEDED",
                message="Bạn đã đạt giới hạn số lượng tệp lưu trữ cho phép.",
            )
        if current_bytes + incoming_size > self._settings.user_max_storage_bytes:
            raise AppError(
                status_code=status.HTTP_403_FORBIDDEN,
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
        stmt = select(FileRecord).where(FileRecord.id == file_id, FileRecord.owner_id == owner_id)
        if for_update:
            stmt = stmt.with_for_update()
        record = (await session.execute(stmt)).scalar_one_or_none()
        if record is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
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
        record = FileRecord(
            owner_id=user.id,
            object_key=object_key,
            original_filename=sanitize_filename(payload.filename),
            declared_mime=payload.content_type,
            file_category=category_for_mime(payload.content_type),
            declared_size=payload.size_bytes,
            status="pending",
            expires_at=now + timedelta(days=self._settings.file_ttl_days),
        )
        session.add(record)
        await session.flush()

        presigned = self._storage.create_presigned_put(
            object_key=object_key,
            content_type=payload.content_type,
            content_length=payload.size_bytes,
        )
        await session.commit()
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
    ) -> FileOut:
        """Verify uploaded object via HEAD (size/etag) under row lock and transition to uploaded."""
        record = await self._get_owned_file(
            session, file_id=file_id, owner_id=user.id, for_update=True
        )
        if record.status in ("uploaded", "validating", "ready"):
            return FileOut.model_validate(record)
        if record.status == "rejected":
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="BAD_REQUEST",
                message="Tệp đã bị từ chối và không thể xác nhận lại.",
            )

        head = await self._storage.head_object(record.object_key)
        if head is None:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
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
            await session.commit()
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="BAD_REQUEST",
                message="Kích thước tệp tải lên không hợp lệ hoặc không khớp khai báo.",
            )

        record.actual_size = head.size
        record.etag = head.etag
        record.status = "uploaded"
        await session.commit()
        if self._queue is not None:
            await self._queue.enqueue_file_validation(str(record.id))
        return FileOut.model_validate(record)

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
        filters = [FileRecord.owner_id == user.id]
        if file_status is not None:
            filters.append(FileRecord.status == file_status)
        if file_category is not None:
            filters.append(FileRecord.file_category == file_category)

        total_stmt = select(func.count(FileRecord.id)).where(*filters)
        total = int((await session.execute(total_stmt)).scalar_one())

        items_stmt = (
            select(FileRecord)
            .where(*filters)
            .order_by(FileRecord.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await session.execute(items_stmt)).scalars().all()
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
                status_code=status.HTTP_400_BAD_REQUEST,
                code="FILE_NOT_READY",
                message="Tệp chưa sẵn sàng để tải xuống.",
            )
        presigned = self._storage.create_presigned_get(
            object_key=record.object_key,
            download_filename=record.original_filename,
            content_type=record.detected_mime or record.declared_mime,
        )
        return FileDownloadUrlResponse(download_url=presigned.url, expires_at=presigned.expires_at)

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
        analyses_stmt = select(Analysis).where(
            Analysis.file_id == record.id,
            Analysis.owner_id == user.id,
        )
        linked_analyses = (await session.execute(analyses_stmt)).scalars().all()
        for analysis in linked_analyses:
            derived_prefix = f"users/{user.id}/derived/{analysis.id}/"
            await self._storage.delete_prefix(derived_prefix)
            for entry in analysis.derived_artifacts or []:
                key = entry.get("object_key") if isinstance(entry, dict) else None
                if isinstance(key, str) and key.startswith(derived_prefix):
                    await self._storage.delete_object(key)

        object_key = record.object_key
        await self._storage.delete_object(object_key)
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
        await session.delete(record)
        await session.commit()
