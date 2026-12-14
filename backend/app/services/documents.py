"""HTTP-agnostic Documents, Versions, Folders, Tags, Clipboard & Trash service (Phase 7)."""

import uuid
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.policy import AccessScope
from app.core.sanitize import sanitize_filename
from app.models.campaign import Campaign
from app.models.document import Document, DocumentVersion, Folder, Tag
from app.models.user import User
from app.models.workspace import Workspace
from app.repositories.document_repository import (
    DocumentRepository,
    FolderRepository,
    TagRepository,
)
from app.repositories.system_settings_repository import SystemSettingsRepository
from app.repositories.workspace_access_repository import WorkspaceAccessRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.campaign import CampaignColorLiteral
from app.schemas.file import AiDisclosureLevel, UpdateFileDisclosureRequest
from app.schemas.document import (
    ClipboardItemSnapshot,
    ClipboardRequest,
    ClipboardResultOut,
    DocumentOut,
    DocumentSortLiteral,
    DocumentUpdateRequest,
    DocumentUploadInitRequest,
    DocumentUploadInitResponse,
    DocumentUploadSlotOut,
    DocumentVersionDownloadOut,
    DocumentVersionInitRequest,
    DocumentVersionListResponse,
    DocumentVersionOut,
    FolderCreateRequest,
    FolderListResponse,
    FolderOut,
    FolderUpdateRequest,
    MediaKindLiteral,
    PaginatedDocuments,
    SubmissionStatusLiteral,
    TagCreateRequest,
    TagListResponse,
    TagOut,
    TrashListResponse,
    VersionUploadStatusLiteral,
)
from app.schemas.file import category_for_mime
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.jobs import JobService, StagedDispatch
from app.services.queue import JobQueueService
from app.services.similarity_cache import bump_workspace_corpus_version
from app.services.storage import StorageService

_MAX_FOLDER_DEPTH = 5
_MAX_TAGS_PER_DOC = 20


def _media_kind_for_mime(mime: str) -> MediaKindLiteral:
    return "image" if category_for_mime(mime) == "image" else "document"


def _can_view_duplicate_flag(scope: AccessScope) -> bool:
    return scope.system_role == "admin" or scope.workspace_role == "reviewer"


def _to_folder_out(folder: Folder) -> FolderOut:
    return FolderOut(
        id=folder.id,
        workspace_id=folder.workspace_id,
        parent_id=folder.parent_id,
        name=folder.name,
        depth=folder.depth,
        created_by=folder.created_by,
        created_at=folder.created_at,
        updated_at=folder.updated_at,
    )


def _to_tag_out(tag: Tag) -> TagOut:
    color_val: CampaignColorLiteral = tag.color  # type: ignore[assignment]
    return TagOut(
        id=tag.id,
        workspace_id=tag.workspace_id,
        name=tag.name,
        color=color_val,
        created_by=tag.created_by,
        created_at=tag.created_at,
    )


def _to_version_out(ver: DocumentVersion) -> DocumentVersionOut:
    media: MediaKindLiteral = ver.media_kind  # type: ignore[assignment]
    up_status: VersionUploadStatusLiteral = ver.upload_status  # type: ignore[assignment]
    disc_level: AiDisclosureLevel | None = (
        ver.ai_disclosure_level  # type: ignore[assignment]
    )
    return DocumentVersionOut(
        id=ver.id,
        document_id=ver.document_id,
        version_no=ver.version_no,
        original_filename=ver.original_filename,
        mime_type=ver.mime_type,
        media_kind=media,
        size_bytes=ver.size_bytes,
        sha256=ver.sha256,
        word_count=ver.word_count,
        image_phash=ver.image_phash,
        image_dhash=ver.image_dhash,
        upload_status=up_status,
        validation_error=ver.validation_error,
        ai_disclosure_level=disc_level,
        ai_disclosure_tools=ver.ai_disclosure_tools,
        ai_disclosure_note=ver.ai_disclosure_note,
        ai_disclosed_at=ver.ai_disclosed_at,
        created_by=ver.created_by,
        created_at=ver.created_at,
    )


def _to_document_out(
    doc: Document,
    *,
    scope: AccessScope,
    owner_name: str | None,
    current_version: DocumentVersion | None,
    tags: list[Tag],
) -> DocumentOut:
    sub_status: SubmissionStatusLiteral = doc.submission_status  # type: ignore[assignment]
    return DocumentOut(
        id=doc.id,
        workspace_id=doc.workspace_id,
        campaign_id=doc.campaign_id,
        folder_id=doc.folder_id,
        owner_id=doc.owner_id,
        owner_name=owner_name,
        title=doc.title,
        current_version_id=doc.current_version_id,
        current_version=_to_version_out(current_version) if current_version else None,
        submission_status=sub_status,
        is_final=doc.is_final,
        is_late=doc.is_late,
        has_cross_author_duplicate=(
            doc.has_cross_author_duplicate if _can_view_duplicate_flag(scope) else None
        ),
        tags=[_to_tag_out(t) for t in tags],
        deleted_at=doc.deleted_at,
        purge_after=doc.purge_after,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


class DocumentService:
    """Business logic for Folders, Tags, Multi-file Upload, Versions, Clipboard & Trash."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: StorageService,
        audit: AuditService,
        queue: JobQueueService | None = None,
        redis: Redis | None = None,
        doc_repo: DocumentRepository | None = None,
        folder_repo: FolderRepository | None = None,
        tag_repo: TagRepository | None = None,
        settings_repo: SystemSettingsRepository | None = None,
        access_repo: WorkspaceAccessRepository | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._audit = audit
        self._queue = queue
        self._redis = redis
        self._jobs = JobService(settings=settings, queue=queue, redis=redis, audit=audit)
        self._pending_tickets: dict[str, StagedDispatch] = {}
        self._docs = doc_repo or DocumentRepository()
        self._folders = folder_repo or FolderRepository()
        self._tags = tag_repo or TagRepository()
        self._settings_repo = settings_repo or SystemSettingsRepository()
        self._access = access_repo or WorkspaceAccessRepository()

    async def enqueue_version_validation(self, version_id: str) -> None:
        """Enqueue document version validation & publish initial `job.updated` SSE post-commit."""
        if self._queue is not None:
            await self._queue.enqueue_document_validation(version_id)
        ticket = self._pending_tickets.pop(version_id, None)
        if ticket is not None:
            await self._jobs.publish_job_snapshot(
                ticket.job, recipient_ids=ticket.notify_user_ids or (ticket.job.created_by,)
            )

    async def _require_workspace(self, session: AsyncSession, scope: AccessScope) -> Workspace:
        ws = await self._docs.get_workspace_active(session, scope=scope)
        if ws is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
                message_key="RESOURCE_NOT_FOUND",
            )
        return ws

    async def _hydrate_documents(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        docs: list[Document],
    ) -> list[DocumentOut]:
        if not docs:
            return []
        doc_ids = [d.id for d in docs]
        owner_ids = [d.owner_id for d in docs]
        ver_ids = [d.current_version_id for d in docs if d.current_version_id is not None]
        owner_map = await self._docs.load_owner_names_map(session, user_ids=owner_ids)
        ver_map = await self._docs.load_versions_map(session, version_ids=ver_ids)
        tags_map = await self._docs.load_tags_map(session, document_ids=doc_ids)
        return [
            _to_document_out(
                d,
                scope=scope,
                owner_name=owner_map.get(d.owner_id),
                current_version=ver_map.get(d.current_version_id) if d.current_version_id else None,
                tags=tags_map.get(d.id, []),
            )
            for d in docs
        ]

    # --- Folders ---

    async def list_folders(
        self, session: AsyncSession, *, scope: AccessScope
    ) -> FolderListResponse:
        """List active hierarchical folders inside workspace."""
        await self._require_workspace(session, scope)
        rows = await self._folders.list_active(session, scope=scope)
        return FolderListResponse(items=[_to_folder_out(r) for r in rows])

    async def create_folder(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        payload: FolderCreateRequest,
        ctx: RequestContext,
    ) -> FolderOut:
        """Create folder under workspace root or parent (depth <= 5, unique sibling name)."""
        ws = await self._require_workspace(session, scope)
        depth = 0
        if payload.parent_id is not None:
            parent = await self._folders.get_active(
                session, scope=scope, folder_id=payload.parent_id
            )
            if parent is None:
                raise AppError(
                    status_code=HTTPStatus.NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy thư mục cha.",
                    message_key="RESOURCE_NOT_FOUND",
                )
            await self._enforce_folder_write_access(session, scope=scope, folder=parent)
            depth = parent.depth + 1
            if depth > _MAX_FOLDER_DEPTH:
                raise AppError(
                    status_code=HTTPStatus.BAD_REQUEST,
                    code="FOLDER_MAX_DEPTH_EXCEEDED",
                    message="Cây thư mục vượt quá độ sâu tối đa 5 cấp.",
                    message_key="FOLDER_MAX_DEPTH_EXCEEDED",
                )

        if await self._folders.name_exists(
            session, scope=scope, parent_id=payload.parent_id, name=payload.name
        ):
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="FOLDER_NAME_CONFLICT",
                message="Tên thư mục đã tồn tại trong cùng thư mục cha.",
                message_key="FOLDER_NAME_CONFLICT",
            )

        folder = await self._folders.add(
            session,
            Folder(
                workspace_id=ws.id,
                parent_id=payload.parent_id,
                name=payload.name,
                depth=depth,
                created_by=actor.id,
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="folder.created",
                resource_type="folder",
                resource_id=folder.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"depth": depth},
            ),
        )
        return _to_folder_out(folder)

    async def _enforce_folder_write_access(
        self, session: AsyncSession, *, scope: AccessScope, folder: Folder
    ) -> None:
        if not scope.owner_only or folder.created_by == scope.actor_id:
            return
        creator_scope = AccessScope(
            actor_id=folder.created_by,
            system_role="user",
            workspace_id=scope.workspace_id,
        )
        creator_member = await self._access.get_membership(session, scope=creator_scope)
        if creator_member is not None and creator_member.role == "reviewer":
            return
        raise AppError(
            status_code=HTTPStatus.FORBIDDEN,
            code="FORBIDDEN",
            message="Bạn không có quyền chỉnh sửa thư mục này.",
            message_key="FORBIDDEN",
        )

    async def update_folder(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        folder_id: uuid.UUID,
        payload: FolderUpdateRequest,
        ctx: RequestContext,
    ) -> FolderOut:
        """Rename and/or reparent folder while blocking cycles and depth > 5."""
        await self._require_workspace(session, scope)
        folder = await self._folders.get_active(session, scope=scope, folder_id=folder_id)
        if folder is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy thư mục.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if scope.owner_only and folder.created_by != actor.id:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Bạn chỉ được chỉnh sửa thư mục cá nhân do mình tạo.",
                message_key="FORBIDDEN",
            )

        reparent = "parent_id" in payload.model_fields_set
        target_parent_id = payload.parent_id if reparent else folder.parent_id
        target_name = payload.name if payload.name is not None else folder.name

        if reparent and target_parent_id != folder.parent_id:
            await self._reparent_folder(
                session, scope=scope, folder=folder, target_parent_id=target_parent_id
            )

        if await self._folders.name_exists(
            session,
            scope=scope,
            parent_id=target_parent_id,
            name=target_name,
            exclude_folder_id=folder.id,
        ):
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="FOLDER_NAME_CONFLICT",
                message="Tên thư mục đã tồn tại.",
                message_key="FOLDER_NAME_CONFLICT",
            )

        folder.name = target_name
        await self._folders.refresh(session, folder)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="folder.updated",
                resource_type="folder",
                resource_id=folder.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
            ),
        )
        return _to_folder_out(folder)

    async def _reparent_folder(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        folder: Folder,
        target_parent_id: uuid.UUID | None,
    ) -> None:
        subtree = await self._folders.list_subtree_with_depths(
            session, scope=scope, root_folder_id=folder.id
        )
        descendant_ids = {fid for fid, _d in subtree}
        max_desc_depth = max((d for _fid, d in subtree), default=folder.depth)
        subtree_height = max_desc_depth - folder.depth

        if target_parent_id is None:
            new_depth = 0
        else:
            if target_parent_id in descendant_ids:
                raise AppError(
                    status_code=HTTPStatus.BAD_REQUEST,
                    code="FOLDER_CYCLE_DETECTED",
                    message="Không thể di chuyển thư mục vào chính nó hoặc thư mục con.",
                    message_key="FOLDER_CYCLE_DETECTED",
                )
            parent = await self._folders.get_active(
                session, scope=scope, folder_id=target_parent_id
            )
            if parent is None:
                raise AppError(
                    status_code=HTTPStatus.NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy thư mục đích.",
                    message_key="RESOURCE_NOT_FOUND",
                )
            await self._enforce_folder_write_access(session, scope=scope, folder=parent)
            new_depth = parent.depth + 1

        if new_depth + subtree_height > _MAX_FOLDER_DEPTH:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="FOLDER_MAX_DEPTH_EXCEEDED",
                message="Cây thư mục vượt quá độ sâu tối đa 5 cấp.",
                message_key="FOLDER_MAX_DEPTH_EXCEEDED",
            )

        delta = new_depth - folder.depth
        folder.parent_id = target_parent_id
        await self._folders.adjust_subtree_depths(
            session,
            scope=scope,
            folder_ids=list(descendant_ids),
            depth_delta=delta,
        )

    async def delete_folder(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        folder_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Soft-delete folder subtree & move contained active docs to Trash (blocks if final)."""
        ws = await self._require_workspace(session, scope)
        folder = await self._folders.get_active(session, scope=scope, folder_id=folder_id)
        if folder is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy thư mục.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if scope.owner_only and folder.created_by != actor.id:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Bạn chỉ được xóa thư mục cá nhân do mình tạo.",
                message_key="FORBIDDEN",
            )

        subtree = await self._folders.list_subtree_with_depths(
            session, scope=scope, root_folder_id=folder.id
        )
        subtree_ids = [fid for fid, _d in subtree]
        if await self._docs.has_final_in_folders(session, scope=scope, folder_ids=subtree_ids):
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="SUBMISSION_FINALIZED",
                message="Thư mục chứa bài nộp đã khóa kết quả và không thể xóa.",
                message_key="SUBMISSION_FINALIZED",
            )

        now = datetime.now(UTC)
        purge_after = now + timedelta(days=ws.retention_days)
        await self._docs.soft_delete_in_folders(
            session,
            scope=scope,
            folder_ids=subtree_ids,
            deleted_by=actor.id,
            deleted_at=now,
            purge_after=purge_after,
        )
        await self._folders.soft_delete_subtree(
            session, scope=scope, folder_ids=subtree_ids, deleted_at=now
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="folder.deleted",
                resource_type="folder",
                resource_id=folder.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"subtree_count": len(subtree_ids)},
            ),
        )

    # --- Tags ---

    async def list_tags(self, session: AsyncSession, *, scope: AccessScope) -> TagListResponse:
        """List colored tags inside workspace."""
        await self._require_workspace(session, scope)
        rows = await self._tags.list_workspace_tags(session, scope=scope)
        return TagListResponse(items=[_to_tag_out(t) for t in rows])

    async def create_tag(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        payload: TagCreateRequest,
        ctx: RequestContext,
    ) -> TagOut:
        """Create workspace tag enforcing unique name."""
        ws = await self._require_workspace(session, scope)
        if await self._tags.name_exists(session, scope=scope, name=payload.name):
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="TAG_NAME_CONFLICT",
                message="Tên nhãn đã tồn tại.",
                message_key="TAG_NAME_CONFLICT",
            )
        tag = await self._tags.add(
            session,
            Tag(
                workspace_id=ws.id,
                name=payload.name,
                color=payload.color,
                created_by=actor.id,
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="tag.created",
                resource_type="tag",
                resource_id=tag.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
            ),
        )
        return _to_tag_out(tag)

    async def delete_tag(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        tag_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Remove tag from workspace cleanly (cascades document_tags)."""
        await self._require_workspace(session, scope)
        tag = await self._tags.get_by_id(session, scope=scope, tag_id=tag_id)
        if tag is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy nhãn.",
                message_key="RESOURCE_NOT_FOUND",
            )
        await self._tags.delete(session, tag)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="tag.deleted",
                resource_type="tag",
                resource_id=tag.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
            ),
        )

    # --- Multi-File Upload & Versioning ---

    def _validate_campaign_upload_window(self, campaign: Campaign, now: datetime) -> bool:
        if campaign.status != "open":
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="CAMPAIGN_NOT_OPEN",
                message="Đợt thu nhận hiện không mở nhận bài.",
                message_key="CAMPAIGN_NOT_OPEN",
            )
        if now < campaign.start_at:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="CAMPAIGN_NOT_STARTED",
                message="Đợt thu nhận chưa tới thời gian mở.",
                message_key="CAMPAIGN_NOT_STARTED",
            )
        if now > campaign.end_at:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="CAMPAIGN_CLOSED_PAST_END",
                message="Đợt thu nhận đã đóng hẳn.",
                message_key="CAMPAIGN_CLOSED_PAST_END",
            )
        is_late = now > campaign.deadline
        if is_late and not campaign.allow_late_submission:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="CAMPAIGN_DEADLINE_PASSED",
                message="Đã quá hạn nộp và không cho phép nộp muộn.",
                message_key="CAMPAIGN_DEADLINE_PASSED",
            )
        return is_late

    async def _validate_upload_policy_items(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        campaign: Campaign | None,
        items: list[tuple[str, int]],
    ) -> None:
        global_cap_mb = await self._settings_repo.get_max_upload_size_mb(
            session, default=self._settings.default_max_upload_size_mb
        )
        global_max_files = await self._settings_repo.get_max_files_per_upload(session, default=10)
        max_bytes = (
            min(campaign.max_file_size_mb, global_cap_mb) * 1024 * 1024
            if campaign is not None
            else min(25, global_cap_mb) * 1024 * 1024
        )
        effective_max_files = (
            min(campaign.max_files_per_submission, global_max_files)
            if campaign is not None
            else global_max_files
        )
        if len(items) > effective_max_files:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="CAMPAIGN_MAX_FILES_EXCEEDED",
                message="Số lượng tệp vượt quá giới hạn mỗi lần nộp cho phép.",
                message_key="CAMPAIGN_MAX_FILES_EXCEEDED",
            )
        for mime, size_bytes in items:
            if campaign is not None and mime not in campaign.allowed_mime_types:
                raise AppError(
                    status_code=HTTPStatus.BAD_REQUEST,
                    code="DOCUMENT_MIME_NOT_ALLOWED",
                    message="Định dạng tệp không thuộc danh sách cho phép của đợt.",
                    message_key="DOCUMENT_MIME_NOT_ALLOWED",
                )
            if size_bytes > max_bytes:
                raise AppError(
                    status_code=HTTPStatus.BAD_REQUEST,
                    code="DOCUMENT_SIZE_EXCEEDED",
                    message="Kích thước tệp vượt quá giới hạn cho phép.",
                    message_key="DOCUMENT_SIZE_EXCEEDED",
                )

        doc_count, total_bytes = await self._docs.get_user_storage_usage(session, scope=scope)
        incoming_bytes = sum(size for _m, size in items)
        if (
            doc_count + len(items) > self._settings.user_max_files
            or total_bytes + incoming_bytes > self._settings.user_max_storage_bytes
        ):
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="QUOTA_EXCEEDED",
                message="Bạn đã vượt quá hạn mức lưu trữ cho phép.",
                message_key="QUOTA_EXCEEDED",
            )

    async def init_batch_upload(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        payload: DocumentUploadInitRequest,
        ctx: RequestContext,
    ) -> DocumentUploadInitResponse:
        """Initialize 1..20 documents + presigned RustFS PUT slots respecting campaign policy."""
        ws = await self._require_workspace(session, scope)
        campaign: Campaign | None = None
        is_late = False
        if payload.campaign_id is not None:
            campaign = await self._docs.get_campaign_in_workspace(
                session, scope=scope, campaign_id=payload.campaign_id
            )
            if campaign is None:
                raise AppError(
                    status_code=HTTPStatus.NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy đợt thu nhận.",
                    message_key="RESOURCE_NOT_FOUND",
                )
            is_late = self._validate_campaign_upload_window(campaign, datetime.now(UTC))
            if campaign.require_ai_disclosure and payload.ai_disclosure_level is None:
                raise AppError(
                    status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                    code="AI_DISCLOSURE_REQUIRED",
                    message="Đợt thu nhận yêu cầu khai báo mức độ sử dụng AI trước khi nộp bài.",
                    message_key="AI_DISCLOSURE_REQUIRED",
                )

        if payload.folder_id is not None:
            folder = await self._folders.get_active(
                session, scope=scope, folder_id=payload.folder_id
            )
            if folder is None:
                raise AppError(
                    status_code=HTTPStatus.NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy thư mục.",
                    message_key="RESOURCE_NOT_FOUND",
                )
            await self._enforce_folder_write_access(session, scope=scope, folder=folder)

        await self._validate_upload_policy_items(
            session,
            scope=scope,
            campaign=campaign,
            items=[(f.content_type, f.size_bytes) for f in payload.files],
        )

        banned_exts = set(await self._settings_repo.get_banned_extensions(session))
        slots: list[DocumentUploadSlotOut] = []
        for item in payload.files:
            clean_name = sanitize_filename(item.filename)
            lower_name = clean_name.lower()
            if any(lower_name.endswith(ext) for ext in banned_exts if ext):
                raise AppError(
                    status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                    code="DOCUMENT_EXTENSION_BANNED",
                    message="Phần mở rộng tệp nằm trong danh sách bị cấm bởi quản trị hệ thống.",
                    message_key="DOCUMENT_EXTENSION_BANNED",
                )
            title = item.title or clean_name
            object_key = f"workspaces/{ws.id}/users/{actor.id}/{uuid.uuid4()}"
            doc = await self._docs.add_document(
                session,
                Document(
                    workspace_id=ws.id,
                    campaign_id=campaign.id if campaign else None,
                    folder_id=payload.folder_id,
                    owner_id=actor.id,
                    title=title[:255],
                    submission_status="submitted",
                    is_late=is_late,
                ),
            )
            disclosed_at = (
                datetime.now(UTC) if payload.ai_disclosure_level is not None else None
            )
            ver = await self._docs.add_version(
                session,
                DocumentVersion(
                    document_id=doc.id,
                    version_no=1,
                    object_key=object_key,
                    original_filename=clean_name,
                    mime_type=item.content_type,
                    media_kind=_media_kind_for_mime(item.content_type),
                    size_bytes=item.size_bytes,
                    upload_status="pending",
                    ai_disclosure_level=payload.ai_disclosure_level,
                    ai_disclosure_tools=payload.ai_disclosure_tools,
                    ai_disclosure_note=payload.ai_disclosure_note,
                    ai_disclosed_at=disclosed_at,
                    created_by=actor.id,
                ),
            )
            presigned = self._storage.create_presigned_put(
                object_key=object_key,
                content_type=item.content_type,
                content_length=item.size_bytes,
            )
            slots.append(
                DocumentUploadSlotOut(
                    document_id=doc.id,
                    version_id=ver.id,
                    version_no=1,
                    title=doc.title,
                    original_filename=clean_name,
                    upload_url=presigned.url,
                    method="PUT",
                    headers=presigned.headers,
                    expires_at=presigned.expires_at,
                )
            )

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="document.batch_upload_init",
                resource_type="workspace",
                resource_id=ws.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"count": len(slots)},
            ),
        )
        return DocumentUploadInitResponse(items=slots)

    async def init_new_version(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        payload: DocumentVersionInitRequest,
        ctx: RequestContext,
    ) -> DocumentUploadSlotOut:
        """Allocate atomic `version_no = MAX+1` presigned PUT upload slot on existing document."""
        ws = await self._require_workspace(session, scope)
        doc = await self._docs.get_document_scoped(
            session, scope=scope, document_id=document_id, for_update=True
        )
        if doc is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if doc.is_final or doc.submission_status == "approved":
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="SUBMISSION_FINALIZED",
                message="Bài nộp đã chốt kết quả cuối cùng, không thể nộp phiên bản mới.",
                message_key="SUBMISSION_FINALIZED",
            )

        campaign: Campaign | None = None
        if doc.campaign_id is not None:
            campaign = await self._docs.get_campaign_in_workspace(
                session, scope=scope, campaign_id=doc.campaign_id
            )
            if campaign is not None:
                is_late = self._validate_campaign_upload_window(campaign, datetime.now(UTC))
            if campaign.require_ai_disclosure and payload.ai_disclosure_level is None:
                raise AppError(
                    status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                    code="AI_DISCLOSURE_REQUIRED",
                    message="Đợt thu nhận yêu cầu khai báo mức độ sử dụng AI trước khi nộp bài.",
                    message_key="AI_DISCLOSURE_REQUIRED",
                )
                if not campaign.allow_resubmission:
                    raise AppError(
                        status_code=HTTPStatus.CONFLICT,
                        code="RESUBMISSION_NOT_ALLOWED",
                        message="Đợt thu nhận không cho phép nộp lại phiên bản mới.",
                        message_key="RESUBMISSION_NOT_ALLOWED",
                    )
                if is_late:
                    doc.is_late = True
                if campaign.require_ai_disclosure and payload.ai_disclosure_level is None:
                    raise AppError(
                        status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                        code="AI_DISCLOSURE_REQUIRED",
                        message="Đợt thu nhận yêu cầu khai báo mức độ sử dụng AI trước khi nộp bài.",
                        message_key="AI_DISCLOSURE_REQUIRED",
                    )

        await self._validate_upload_policy_items(
            session,
            scope=scope,
            campaign=campaign,
            items=[(payload.content_type, payload.size_bytes)],
        )

        next_no = await self._docs.next_version_no(session, document_id=doc.id)
        if campaign is not None and (next_no - 1) > campaign.max_resubmissions:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="MAX_RESUBMISSIONS_REACHED",
                message="Đã đạt giới hạn số lần nộp lại phiên bản cho phép.",
                message_key="MAX_RESUBMISSIONS_REACHED",
            )

        clean_name = sanitize_filename(payload.filename)
        object_key = f"workspaces/{ws.id}/users/{doc.owner_id}/{uuid.uuid4()}"
        disclosed_at = datetime.now(UTC) if payload.ai_disclosure_level is not None else None
        ver = await self._docs.add_version(
            session,
            DocumentVersion(
                document_id=doc.id,
                version_no=next_no,
                object_key=object_key,
                original_filename=clean_name,
                mime_type=payload.content_type,
                media_kind=_media_kind_for_mime(payload.content_type),
                size_bytes=payload.size_bytes,
                upload_status="pending",
                ai_disclosure_level=payload.ai_disclosure_level,
                ai_disclosure_tools=payload.ai_disclosure_tools,
                ai_disclosure_note=payload.ai_disclosure_note,
                ai_disclosed_at=disclosed_at,
                created_by=actor.id,
            ),
        )
        presigned = self._storage.create_presigned_put(
            object_key=object_key,
            content_type=payload.content_type,
            content_length=payload.size_bytes,
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="document.version_init",
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"version_no": next_no},
            ),
        )
        return DocumentUploadSlotOut(
            document_id=doc.id,
            version_id=ver.id,
            version_no=next_no,
            title=doc.title,
            original_filename=clean_name,
            upload_url=presigned.url,
            method="PUT",
            headers=presigned.headers,
            expires_at=presigned.expires_at,
        )

    async def complete_version_upload(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        ctx: RequestContext,
    ) -> DocumentVersionOut:
        """Confirm S3 PUT upload via head_object, stage `uploaded`, & refresh timestamps."""
        await self._require_workspace(session, scope)
        pair = await self._docs.get_version_scoped(
            session, scope=scope, document_id=document_id, version_id=version_id
        )
        if pair is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy phiên bản tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        doc, ver = pair
        if ver.upload_status in ("uploaded", "validated"):
            return _to_version_out(ver)

        head = await self._storage.head_object(ver.object_key)
        if head is None or head.size < 16:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="UPLOAD_INCOMPLETE",
                message="Tệp chưa được tải lên kho lưu trữ hoàn chỉnh.",
                message_key="UPLOAD_INCOMPLETE",
            )
        ver.size_bytes = head.size
        ver.upload_status = "uploaded"
        await self._docs.refresh_version(session, ver)
        _, ticket = await self._jobs.stage_job(
            session,
            queue_name="analysis",
            job_type="validate",
            workspace_id=doc.workspace_id,
            created_by=actor.id,
            resource_type="document_version",
            resource_id=ver.id,
            arq_func="validate_document_version_job",
            args=(str(ver.id),),
            idempotency_key=f"docval:{ver.id}",
            payload_json={
                "document_id": str(doc.id),
                "version_no": ver.version_no,
                "filename": ver.original_filename,
                "size_bytes": ver.size_bytes,
            },
        )
        if ticket is not None:
            self._pending_tickets[str(ver.id)] = ticket
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="document.version_completed",
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"version_id": str(ver.id)},
            ),
        )
        return _to_version_out(ver)

    # --- Search, Read, Versions, Update, Download ---

    async def list_documents(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        q: str | None,
        campaign_id: uuid.UUID | None,
        folder_id_raw: str | None,
        tag_ids: list[uuid.UUID],
        status_filter: SubmissionStatusLiteral | None,
        media_kind: MediaKindLiteral | None,
        is_late: bool | None,
        owner_id: uuid.UUID | None,
        has_duplicate: bool | None,
        date_from: datetime | None,
        date_to: datetime | None,
        sort_by: DocumentSortLiteral,
        limit: int,
        offset: int,
    ) -> PaginatedDocuments:
        """Search documents inside workspace honoring RBAC visibility rules."""
        await self._require_workspace(session, scope)
        effective_scope = scope
        effective_status = status_filter
        if scope.workspace_role in ("member", "guest"):
            # Member/Guest see only approved public documents in workspace
            effective_status = "approved"
            if status_filter is not None and status_filter != "approved":
                return PaginatedDocuments(items=[], total=0, limit=limit, offset=offset)

        root_only = folder_id_raw == "root"
        parsed_folder_id: uuid.UUID | None = None
        if folder_id_raw and not root_only:
            try:
                parsed_folder_id = uuid.UUID(folder_id_raw)
            except ValueError as exc:
                raise AppError(
                    status_code=HTTPStatus.BAD_REQUEST,
                    code="VALIDATION_ERROR",
                    message="folder_id không hợp lệ.",
                    message_key="VALIDATION_ERROR",
                ) from exc

        rows, total = await self._docs.search_documents_scoped(
            session,
            scope=effective_scope,
            q=q,
            campaign_id=campaign_id,
            folder_id=parsed_folder_id,
            root_folder_only=root_only,
            tag_ids=tag_ids,
            status_filter=effective_status,
            media_kind=media_kind,
            is_late=is_late,
            owner_filter=owner_id,
            has_duplicate=has_duplicate,
            date_from=date_from,
            date_to=date_to,
            sort_by=sort_by,
            limit=limit,
            offset=offset,
        )
        items = await self._hydrate_documents(session, scope=scope, docs=rows)
        return PaginatedDocuments(items=items, total=total, limit=limit, offset=offset)

    async def get_document(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        ctx: RequestContext,
    ) -> DocumentOut:
        """Fetch document detail; writes mandatory audit event when Admin reads content."""
        await self._require_workspace(session, scope)
        doc = await self._docs.get_document_scoped(session, scope=scope, document_id=document_id)
        if doc is None or (
            scope.workspace_role in ("member", "guest") and doc.submission_status != "approved"
        ):
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if scope.system_role == "admin":
            await self._audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=actor.id,
                    event_type="admin.read_submission_content",
                    resource_type="document",
                    resource_id=doc.id,
                    outcome="success",
                    request_id=ctx.request_id,
                    ip_address=ctx.ip_address,
                    metadata={"workspace_id": str(doc.workspace_id)},
                ),
            )
        hydrated = await self._hydrate_documents(session, scope=scope, docs=[doc])
        return hydrated[0]

    async def list_versions(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> DocumentVersionListResponse:
        """List all upload versions of an accessible document newest-first."""
        await self._require_workspace(session, scope)
        doc = await self._docs.get_document_scoped(session, scope=scope, document_id=document_id)
        if doc is None or (
            scope.workspace_role in ("member", "guest") and doc.submission_status != "approved"
        ):
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        versions = await self._docs.list_versions_for_document(
            session, scope=scope, document_id=doc.id
        )
        return DocumentVersionListResponse(items=[_to_version_out(v) for v in versions])

    async def get_version_download_url(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        ctx: RequestContext,
    ) -> DocumentVersionDownloadOut:
        """Generate <= 2 min presigned GET attachment URL cleanly."""
        await self._require_workspace(session, scope)
        pair = await self._docs.get_version_scoped(
            session, scope=scope, document_id=document_id, version_id=version_id
        )
        if pair is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy phiên bản tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        doc, ver = pair
        if scope.workspace_role in ("member", "guest") and doc.submission_status != "approved":
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if ver.upload_status == "pending":
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="FILE_NOT_READY",
                message="Phiên bản tệp chưa sẵn sàng để tải xuống.",
                message_key="FILE_NOT_READY",
            )
        if scope.system_role == "admin":
            await self._audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=actor.id,
                    event_type="admin.read_submission_content",
                    resource_type="document",
                    resource_id=doc.id,
                    outcome="success",
                    request_id=ctx.request_id,
                    ip_address=ctx.ip_address,
                    metadata={"version_id": str(ver.id), "action": "download"},
                ),
            )
        presigned = self._storage.create_presigned_get(
            object_key=ver.object_key,
            download_filename=ver.original_filename,
            content_type=ver.mime_type,
        )
        return DocumentVersionDownloadOut(
            download_url=presigned.url, expires_at=presigned.expires_at
        )

    async def update_version_disclosure(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        payload: UpdateFileDisclosureRequest,
        ctx: RequestContext,
    ) -> DocumentVersionOut:
        """Declare or update AI usage transparency disclosure on an owned document version."""
        await self._require_workspace(session, scope)
        pair = await self._docs.get_version_scoped(
            session, scope=scope, document_id=document_id, version_id=version_id
        )
        if pair is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy phiên bản tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        doc, ver = pair
        if doc.owner_id != actor.id and scope.system_role != "admin":
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Chỉ tác giả bài nộp mới có quyền cập nhật khai báo sử dụng AI.",
                message_key="FORBIDDEN",
            )
        if doc.is_final:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="SUBMISSION_FINALIZED",
                message="Bài nộp đã chốt kết quả cuối cùng, không thể sửa khai báo.",
                message_key="SUBMISSION_FINALIZED",
            )

        old_level = ver.ai_disclosure_level
        ver.ai_disclosure_level = payload.ai_disclosure_level
        ver.ai_disclosure_tools = payload.ai_disclosure_tools
        ver.ai_disclosure_note = payload.ai_disclosure_note
        ver.ai_disclosed_at = datetime.now(UTC)

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="document_version.disclosure_updated",
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "version_id": str(ver.id),
                    "old_level": old_level,
                    "new_level": ver.ai_disclosure_level,
                },
            ),
        )
        return _to_version_out(ver)

    async def update_document(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        payload: DocumentUpdateRequest,
        ctx: RequestContext,
    ) -> DocumentOut:
        """Rename, move to folder, or update assigned tags (<= 20 tags, blocks if finalized)."""
        await self._require_workspace(session, scope)
        doc = await self._docs.get_document_scoped(session, scope=scope, document_id=document_id)
        if doc is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if doc.is_final:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="SUBMISSION_FINALIZED",
                message="Bài nộp đã khóa kết luận và không thể thay đổi.",
                message_key="SUBMISSION_FINALIZED",
            )

        fields_set = payload.model_fields_set
        if payload.title is not None:
            doc.title = payload.title
        if "folder_id" in fields_set:
            if payload.folder_id is not None:
                folder = await self._folders.get_active(
                    session, scope=scope, folder_id=payload.folder_id
                )
                if folder is None:
                    raise AppError(
                        status_code=HTTPStatus.NOT_FOUND,
                        code="RESOURCE_NOT_FOUND",
                        message="Không tìm thấy thư mục đích.",
                        message_key="RESOURCE_NOT_FOUND",
                    )
                await self._enforce_folder_write_access(session, scope=scope, folder=folder)
            doc.folder_id = payload.folder_id

        if payload.tag_ids is not None:
            dedup_tags = list(dict.fromkeys(payload.tag_ids))
            if len(dedup_tags) > _MAX_TAGS_PER_DOC:
                raise AppError(
                    status_code=HTTPStatus.BAD_REQUEST,
                    code="TOO_MANY_TAGS",
                    message="Mỗi tài liệu chỉ được gắn tối đa 20 nhãn.",
                    message_key="TOO_MANY_TAGS",
                )
            valid_tags = await self._tags.get_many_by_ids(session, scope=scope, tag_ids=dedup_tags)
            if len(valid_tags) != len(dedup_tags):
                raise AppError(
                    status_code=HTTPStatus.NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Một hoặc nhiều nhãn không thuộc không gian làm việc này.",
                    message_key="RESOURCE_NOT_FOUND",
                )
            await self._docs.replace_document_tags(session, document_id=doc.id, tag_ids=dedup_tags)

        await self._docs.refresh_document(session, doc)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="document.updated",
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
            ),
        )
        hydrated = await self._hydrate_documents(session, scope=scope, docs=[doc])
        return hydrated[0]

    # --- Server-Side Clipboard (Copy / Move) ---

    async def execute_clipboard(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        payload: ClipboardRequest,
        ctx: RequestContext,
    ) -> ClipboardResultOut:
        """Copy (creating independent RustFS objects) or Move selected workspace documents."""
        ws = await self._require_workspace(session, scope)
        if payload.target_folder_id is not None:
            target = await self._folders.get_active(
                session, scope=scope, folder_id=payload.target_folder_id
            )
            if target is None:
                raise AppError(
                    status_code=HTTPStatus.NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy thư mục đích.",
                    message_key="RESOURCE_NOT_FOUND",
                )
            await self._enforce_folder_write_access(session, scope=scope, folder=target)

        dedup_ids = list(dict.fromkeys(payload.document_ids))
        sources = await self._docs.list_documents_by_ids_scoped(
            session, scope=scope, document_ids=dedup_ids
        )
        if len(sources) != len(dedup_ids):
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy một hoặc nhiều tài liệu trong không gian làm việc.",
                message_key="RESOURCE_NOT_FOUND",
            )

        if payload.action == "move":
            snapshots: list[ClipboardItemSnapshot] = []
            for doc in sources:
                if doc.is_final:
                    raise AppError(
                        status_code=HTTPStatus.CONFLICT,
                        code="SUBMISSION_FINALIZED",
                        message="Bài nộp đã chốt kết quả cuối cùng, không thể di chuyển.",
                        message_key="SUBMISSION_FINALIZED",
                    )
                prev = doc.folder_id
                doc.folder_id = payload.target_folder_id
                snapshots.append(
                    ClipboardItemSnapshot(
                        document_id=doc.id,
                        previous_folder_id=prev,
                        new_folder_id=payload.target_folder_id,
                    )
                )
                await self._docs.refresh_document(session, doc)
            await self._audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=actor.id,
                    event_type="document.clipboard_moved",
                    resource_type="workspace",
                    resource_id=ws.id,
                    outcome="success",
                    request_id=ctx.request_id,
                    ip_address=ctx.ip_address,
                    metadata={"count": len(sources)},
                ),
            )
            hydrated = await self._hydrate_documents(session, scope=scope, docs=sources)
            return ClipboardResultOut(
                action="move",
                affected_count=len(hydrated),
                items=hydrated,
                snapshots=snapshots,
            )

        # Action == "copy": verify quota + perform S3 copy_object into isolated keys
        versions_map = await self._docs.list_versions_for_documents(
            session, document_ids=[d.id for d in sources]
        )
        copy_bytes = sum(
            v.size_bytes
            for d in sources
            for v in versions_map.get(d.id, [])
            if v.upload_status != "failed"
        )
        doc_count, total_bytes = await self._docs.get_user_storage_usage(session, scope=scope)
        if (
            doc_count + len(sources) > self._settings.user_max_files
            or total_bytes + copy_bytes > self._settings.user_max_storage_bytes
        ):
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="QUOTA_EXCEEDED",
                message="Sao chép sẽ vượt quá hạn mức lưu trữ cho phép.",
                message_key="QUOTA_EXCEEDED",
            )

        copied_docs: list[Document] = []
        created_s3_keys: list[str] = []
        try:
            for src in sources:
                new_title = await self._next_non_conflicting_title(
                    session,
                    scope=scope,
                    folder_id=payload.target_folder_id,
                    owner_id=actor.id,
                    base_title=f"{src.title[:240]} (Copy)",
                )
                clone = await self._docs.add_document(
                    session,
                    Document(
                        workspace_id=ws.id,
                        campaign_id=None,
                        folder_id=payload.target_folder_id,
                        owner_id=actor.id,
                        title=new_title,
                        submission_status="submitted",
                        is_final=False,
                        is_late=False,
                        has_cross_author_duplicate=False,
                    ),
                )
                src_versions = [
                    v for v in versions_map.get(src.id, []) if v.upload_status == "validated"
                ] or [v for v in versions_map.get(src.id, []) if v.upload_status != "failed"]
                last_ver: DocumentVersion | None = None
                for idx, src_v in enumerate(src_versions, start=1):
                    dst_key = f"workspaces/{ws.id}/users/{actor.id}/{uuid.uuid4()}"
                    await self._storage.copy_object(source_key=src_v.object_key, dest_key=dst_key)
                    created_s3_keys.append(dst_key)

                    dst_text_key: str | None = None
                    new_ver_id = uuid.uuid4()
                    if src_v.extracted_text_key:
                        dst_text_key = (
                            f"workspaces/{ws.id}/users/{actor.id}/derived/{new_ver_id}_text.txt"
                        )
                        await self._storage.copy_object(
                            source_key=src_v.extracted_text_key, dest_key=dst_text_key
                        )
                        created_s3_keys.append(dst_text_key)

                    last_ver = await self._docs.add_version(
                        session,
                        DocumentVersion(
                            id=new_ver_id,
                            document_id=clone.id,
                            version_no=idx,
                            object_key=dst_key,
                            original_filename=src_v.original_filename,
                            mime_type=src_v.mime_type,
                            media_kind=src_v.media_kind,
                            size_bytes=src_v.size_bytes,
                            sha256=src_v.sha256,
                            extracted_text_key=dst_text_key,
                            word_count=src_v.word_count,
                            image_phash=src_v.image_phash,
                            image_dhash=src_v.image_dhash,
                            upload_status=src_v.upload_status,
                            created_by=actor.id,
                        ),
                    )
                if last_ver is not None:
                    clone.current_version_id = last_ver.id
                    if last_ver.upload_status == "validated":
                        clone.submission_status = "pending_review"
                    await self._docs.refresh_document(session, clone)
                copied_docs.append(clone)
        except Exception:
            await self._storage.delete_objects(created_s3_keys)
            raise

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="document.clipboard_copied",
                resource_type="workspace",
                resource_id=ws.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"count": len(copied_docs)},
            ),
        )
        hydrated = await self._hydrate_documents(session, scope=scope, docs=copied_docs)
        return ClipboardResultOut(
            action="copy",
            affected_count=len(hydrated),
            items=hydrated,
            snapshots=[
                ClipboardItemSnapshot(
                    document_id=d.id, previous_folder_id=None, new_folder_id=d.folder_id
                )
                for d in copied_docs
            ],
        )

    async def _next_non_conflicting_title(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        folder_id: uuid.UUID | None,
        owner_id: uuid.UUID,
        base_title: str,
    ) -> str:
        candidate = base_title[:255]
        suffix = 1
        while await self._docs.active_title_exists(
            session, scope=scope, folder_id=folder_id, owner_id=owner_id, title=candidate
        ):
            suffix += 1
            candidate = f"{base_title[:245]} ({suffix})"
        return candidate

    # --- 30-Day Soft Delete Trash, Restore & Permanent Purge ---

    async def soft_delete_document(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        ctx: RequestContext,
    ) -> DocumentOut:
        """Move active document into Trash with `purge_after = now + retention_days`."""
        ws = await self._require_workspace(session, scope)
        doc = await self._docs.get_document_scoped(session, scope=scope, document_id=document_id)
        if doc is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if doc.is_final:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="SUBMISSION_FINALIZED",
                message="Bài nộp đã khóa kết luận và không thể xóa.",
                message_key="SUBMISSION_FINALIZED",
            )
        now = datetime.now(UTC)
        doc.deleted_at = now
        doc.deleted_by = actor.id
        doc.purge_after = now + timedelta(days=ws.retention_days)
        await self._docs.refresh_document(session, doc)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="document.trashed",
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"purge_after": doc.purge_after.isoformat()},
            ),
        )
        hydrated = await self._hydrate_documents(session, scope=scope, docs=[doc])
        return hydrated[0]

    async def list_trash(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        limit: int,
        offset: int,
    ) -> TrashListResponse:
        """List workspace Trash items visible to caller."""
        ws = await self._require_workspace(session, scope)
        rows, total = await self._docs.list_trash_scoped(
            session, scope=scope, limit=limit, offset=offset
        )
        items = await self._hydrate_documents(session, scope=scope, docs=rows)
        return TrashListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            retention_days=ws.retention_days,
        )

    async def restore_from_trash(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        ctx: RequestContext,
    ) -> DocumentOut:
        """Restore Trash item before retention expiry, handling deleted folders & collisions."""
        await self._require_workspace(session, scope)
        doc = await self._docs.get_document_scoped(
            session,
            scope=scope,
            document_id=document_id,
            include_deleted=True,
            for_update=True,
        )
        if doc is None or doc.deleted_at is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu trong Thùng rác.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if doc.purge_after is not None and doc.purge_after <= datetime.now(UTC):
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="TRASH_ITEM_EXPIRED",
                message="Tài liệu đã hết hạn lưu giữ trong Thùng rác và không thể khôi phục.",
                message_key="TRASH_ITEM_EXPIRED",
            )
        if doc.folder_id is not None:
            active_folder = await self._folders.get_active(
                session, scope=scope, folder_id=doc.folder_id
            )
            if active_folder is None:
                doc.folder_id = None

        if await self._docs.active_title_exists(
            session,
            scope=scope,
            folder_id=doc.folder_id,
            owner_id=doc.owner_id,
            title=doc.title,
            exclude_doc_id=doc.id,
        ):
            doc.title = await self._next_non_conflicting_title(
                session,
                scope=scope,
                folder_id=doc.folder_id,
                owner_id=doc.owner_id,
                base_title=f"{doc.title[:235]} (Restored)",
            )

        doc.deleted_at = None
        doc.deleted_by = None
        doc.purge_after = None
        await self._docs.refresh_document(session, doc)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="document.restored",
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
            ),
        )
        hydrated = await self._hydrate_documents(session, scope=scope, docs=[doc])
        return hydrated[0]

    async def purge_document(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        ctx: RequestContext,
    ) -> list[str]:
        """Permanently purge a Trash document and return RustFS object keys for cleanup."""
        await self._require_workspace(session, scope)
        doc = await self._docs.get_document_scoped(
            session,
            scope=scope,
            document_id=document_id,
            include_deleted=True,
            for_update=True,
        )
        if doc is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if doc.deleted_at is None:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="DOCUMENT_NOT_IN_TRASH",
                message="Chỉ có thể xóa vĩnh viễn tài liệu đang ở trong Thùng rác.",
                message_key="DOCUMENT_NOT_IN_TRASH",
            )

        s3_keys = await self._docs.list_version_storage_keys_system(session, document_id=doc.id)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="document.purged",
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"keys_removed": len(s3_keys)},
            ),
        )
        await self._docs.delete_document_row(session, doc)
        return s3_keys

    async def delete_storage_keys(
        self, keys: list[str], *, workspace_id: uuid.UUID | None = None
    ) -> None:
        """Delete RustFS keys cleanly after transaction commit and invalidate similarity cache."""
        await self._storage.delete_objects(keys)
        if workspace_id is not None:
            await bump_workspace_corpus_version(
                self._redis, workspace_id=workspace_id, include_cross_global=True
            )
