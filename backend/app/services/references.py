"""HTTP-agnostic business logic for Workspace Reference Library management (Phase 10)."""

import re
import uuid
from http import HTTPStatus
from typing import cast

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.policy import AccessScope
from app.models.similarity import ReferenceDocument
from app.models.user import User
from app.repositories.reference_repository import ReferenceRepository
from app.repositories.workspace_repository import WorkspaceRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.similarity import (
    PaginatedReferencesOut,
    ReferenceDocumentOut,
    ReferenceMediaKindLiteral,
    ReferenceStatusLiteral,
    ReferenceUploadCompleteRequest,
    ReferenceUploadInitOut,
    ReferenceUploadInitRequest,
)
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.jobs import JobService, StagedDispatch
from app.services.queue import JobQueueService
from app.services.similarity_cache import bump_workspace_corpus_version
from app.services.storage import StorageService

_ALLOWED_REF_MIME_MAP: dict[str, ReferenceMediaKindLiteral] = {
    "image/jpeg": "image",
    "image/png": "image",
    "image/webp": "image",
    "application/pdf": "document",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "document",
}
_SAFE_FILENAME_RE = re.compile(r"[^\w.\- ()]+", re.UNICODE)


def _sanitize_filename(name: str) -> str:
    cleaned = _SAFE_FILENAME_RE.sub("_", name.strip())
    return cleaned[:200] or "reference.bin"


def to_reference_out(ref: ReferenceDocument) -> ReferenceDocumentOut:
    """Convert ReferenceDocument ORM row into safe API response DTO."""
    return ReferenceDocumentOut(
        id=ref.id,
        workspace_id=ref.workspace_id,
        title=ref.title,
        source_label=ref.source_label,
        is_template_exclusion=bool(ref.is_template_exclusion),
        original_filename=ref.original_filename,
        mime_type=ref.mime_type,
        media_kind=cast(ReferenceMediaKindLiteral, ref.media_kind),
        size_bytes=int(ref.size_bytes),
        sha256=ref.sha256,
        word_count=ref.word_count,
        status=cast(ReferenceStatusLiteral, ref.status),
        error_code=ref.error_code,
        uploaded_by=ref.uploaded_by,
        created_at=ref.created_at,
    )


class ReferenceService:
    """Service layer managing workspace reference documents & incremental index jobs."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: StorageService,
        audit: AuditService,
        queue: JobQueueService | None = None,
        redis: Redis | None = None,
        ref_repo: ReferenceRepository | None = None,
        ws_repo: WorkspaceRepository | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._audit = audit
        self._queue = queue
        self._redis = redis
        self._refs = ref_repo or ReferenceRepository()
        self._workspaces = ws_repo or WorkspaceRepository()

    async def _require_workspace(self, session: AsyncSession, scope: AccessScope) -> uuid.UUID:
        assert scope.workspace_id is not None
        if scope.system_role == "admin":
            ws = await self._workspaces.get_by_id_raw(session, scope.workspace_id)
            if ws is None:
                raise AppError(
                    status_code=HTTPStatus.NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy không gian làm việc.",
                    message_key="RESOURCE_NOT_FOUND",
                )
            return ws.id
        detail = await self._workspaces.get_scoped_detail(session, scope=scope)
        if detail is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
                message_key="RESOURCE_NOT_FOUND",
            )
        return detail[0].id

    async def list_references(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        search_query: str | None = None,
        status_filter: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedReferencesOut:
        """List workspace Reference Library items with optional pg_trgm search."""
        await self._require_workspace(session, scope)
        items, total = await self._refs.list_active(
            session,
            scope=scope,
            search_query=search_query,
            status_filter=status_filter,
            limit=limit,
            offset=offset,
        )
        return PaginatedReferencesOut(
            items=[to_reference_out(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def init_reference_upload(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        payload: ReferenceUploadInitRequest,
        ctx: RequestContext | None = None,
    ) -> ReferenceUploadInitOut:
        """Validate MIME/quota, allocate server object key, & issue short-lived PUT URL."""
        ws_id = await self._require_workspace(session, scope)
        mime_norm = payload.mime_type.strip().lower()
        media_kind = _ALLOWED_REF_MIME_MAP.get(mime_norm)
        if media_kind is None:
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="DOCUMENT_MIME_NOT_ALLOWED",
                message="Định dạng tệp tham chiếu không được hỗ trợ.",
                message_key="DOCUMENT_MIME_NOT_ALLOWED",
            )

        active_count = await self._refs.count_active(session, scope=scope)
        if active_count >= self._settings.reference_max_per_workspace:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="REFERENCE_QUOTA_EXCEEDED",
                message="Thư viện tham chiếu của workspace đã đạt giới hạn.",
                message_key="REFERENCE_QUOTA_EXCEEDED",
            )

        ref_id = uuid.uuid4()
        object_key = f"workspaces/{ws_id}/references/{ref_id}_{uuid.uuid4().hex}"
        ref_row = ReferenceDocument(
            id=ref_id,
            workspace_id=ws_id,
            title=payload.title,
            source_label=payload.source_label,
            is_template_exclusion=payload.is_template_exclusion,
            object_key=object_key,
            original_filename=_sanitize_filename(payload.original_filename),
            mime_type=mime_norm,
            media_kind=media_kind,
            size_bytes=payload.size_bytes,
            status="pending",
            uploaded_by=actor.id,
        )
        await self._refs.create(session, scope=scope, ref=ref_row)

        presigned = self._storage.create_presigned_put(
            object_key=object_key,
            content_type=mime_norm,
            content_length=payload.size_bytes,
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="reference.upload_initialized",
                resource_type="reference_document",
                resource_id=ref_id,
                outcome="success",
                request_id=ctx.request_id if ctx else None,
                ip_address=ctx.ip_address if ctx else None,
                metadata={"workspace_id": str(ws_id), "mime_type": mime_norm},
            ),
        )
        return ReferenceUploadInitOut(
            reference_id=ref_id,
            workspace_id=ws_id,
            upload_url=presigned.url,
            headers=dict(presigned.headers),
            expires_in=self._settings.presign_put_ttl_seconds,
            status="pending",
        )

    async def complete_reference_upload(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        reference_id: uuid.UUID,
        payload: ReferenceUploadCompleteRequest | None = None,
        ctx: RequestContext | None = None,
    ) -> tuple[ReferenceDocumentOut, StagedDispatch | None]:
        """Confirm object upload in RustFS and enqueue reference indexing job."""
        ws_id = await self._require_workspace(session, scope)
        ref_row = await self._refs.get_active(
            session, scope=scope, reference_id=reference_id, for_update=True
        )
        if ref_row is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu tham chiếu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        head = await self._storage.head_object(ref_row.object_key)
        if head is None or head.size <= 0:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="UPLOAD_INCOMPLETE",
                message="Tệp tham chiếu chưa được tải lên lưu trữ.",
                message_key="UPLOAD_INCOMPLETE",
            )
        ref_row.size_bytes = head.size
        if payload and payload.expected_sha256:
            ref_row.sha256 = payload.expected_sha256.lower()

        job_svc = JobService(
            settings=self._settings, queue=self._queue, redis=self._redis, audit=self._audit
        )
        _, ticket = await job_svc.stage_job(
            session,
            queue_name="analysis",
            job_type="reference_index",
            workspace_id=ws_id,
            created_by=actor.id,
            resource_type="reference_document",
            resource_id=ref_row.id,
            arq_func="index_reference_document_job",
            args=(str(ref_row.id),),
            idempotency_key=f"ref_idx:{ref_row.id}",
            payload_json={"reference_id": str(ref_row.id), "title": ref_row.title},
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="reference.upload_completed",
                resource_type="reference_document",
                resource_id=ref_row.id,
                outcome="success",
                request_id=ctx.request_id if ctx else None,
                ip_address=ctx.ip_address if ctx else None,
                metadata={"workspace_id": str(ws_id)},
            ),
        )
        return to_reference_out(ref_row), ticket

    async def dispatch_ticket(self, ticket: StagedDispatch | None) -> None:
        """Forward staged arq job after DB commit."""
        if ticket is None:
            return
        job_svc = JobService(
            settings=self._settings, queue=self._queue, redis=self._redis, audit=self._audit
        )
        await job_svc.dispatch_ticket(ticket)

    async def delete_reference(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        reference_id: uuid.UUID,
        ctx: RequestContext | None = None,
    ) -> tuple[list[str], uuid.UUID]:
        """Remove a ReferenceDocument + fingerprints inside scope and return S3 keys."""
        ws_id = await self._require_workspace(session, scope)
        ref_row = await self._refs.get_active(
            session, scope=scope, reference_id=reference_id, for_update=True
        )
        if ref_row is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu tham chiếu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        keys = await self._refs.delete_permanent_scoped(session, scope=scope, ref=ref_row)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="reference.deleted",
                resource_type="reference_document",
                resource_id=reference_id,
                outcome="success",
                request_id=ctx.request_id if ctx else None,
                ip_address=ctx.ip_address if ctx else None,
                metadata={"workspace_id": str(ws_id), "keys_removed": len(keys)},
            ),
        )
        return keys, ws_id

    async def cleanup_deleted_reference(self, *, keys: list[str], workspace_id: uuid.UUID) -> None:
        """Delete RustFS reference objects & invalidate similarity corpus cache after commit."""
        if keys:
            await self._storage.delete_objects(keys)
        await bump_workspace_corpus_version(self._redis, workspace_id=workspace_id)
