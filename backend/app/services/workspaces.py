"""HTTP-agnostic Workspace, Member, Ownership & Invite service (Phase 5)."""

import re
import secrets
import unicodedata
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import cast

from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.policy import AccessScope
from app.core.rate_limit import AuthRateLimiter
from app.core.security import generate_opaque_token, hash_opaque_token
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceInvite, WorkspaceMember
from app.repositories.workspace_repository import WorkspaceRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.user import AcceptedMessageResponse
from app.schemas.workspace import (
    AcceptInviteRequest,
    AcceptInviteResponse,
    CoverInitRequest,
    CoverInitResponse,
    InviteTypeLiteral,
    PaginatedWorkspaceMembers,
    WorkspaceCreateRequest,
    WorkspaceInviteCreateRequest,
    WorkspaceInviteListResponse,
    WorkspaceInviteOut,
    WorkspaceListResponse,
    WorkspaceMemberOut,
    WorkspaceRoleLiteral,
    WorkspaceSummaryOut,
    WorkspaceType,
    WorkspaceUpdateRequest,
    normalize_slug,
)
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.auth_emails import (
    OutgoingEmail,
    build_workspace_invite_email,
    build_workspace_joined_email,
    dispatch_outgoing_emails,
)
from app.services.queue import JobQueueService
from app.services.similarity_cache import bump_workspace_corpus_version
from app.services.storage import StorageService, validate_object_key

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_LENGTH = 10
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_MULTI_DASH_RE = re.compile(r"-{2,}")


def fold_slug_from_name(name: str) -> str:
    """Fold Unicode (including Vietnamese diacritics) into a URL-safe slug candidate."""
    replaced = name.replace("đ", "d").replace("Đ", "d")
    normalized = unicodedata.normalize("NFKD", replaced)
    ascii_str = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn").lower()
    dashed = _MULTI_DASH_RE.sub("-", _NON_ALNUM_RE.sub("-", ascii_str)).strip("-")
    if len(dashed) < 3:
        dashed = f"ws-{dashed or 'team'}"
    base = dashed[:68].rstrip("-")
    try:
        return normalize_slug(base)
    except ValueError:
        return f"ws-{base[:64]}"


def generate_invite_code() -> tuple[str, str, str]:
    """Generate unambiguous 10-char code, formatted string, & safe prefix hint."""
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))
    formatted = f"{raw[:5]}-{raw[5:]}"
    hint = f"{raw[:4]}-••••"
    return raw, formatted, hint


def _require_scope_ws_id(scope: AccessScope) -> uuid.UUID:
    """Return scoped workspace ID cleanly or raise 404 without assertions."""
    if scope.workspace_id is None:
        raise AppError(
            status_code=HTTPStatus.NOT_FOUND,
            code="RESOURCE_NOT_FOUND",
            message="Không tìm thấy không gian làm việc.",
        )
    return scope.workspace_id


class WorkspaceService:
    """Orchestrates workspaces, membership RBAC guards, ownership transfer, & invites."""

    def __init__(
        self,
        *,
        settings: Settings,
        rate_limiter: AuthRateLimiter,
        audit: AuditService,
        storage: StorageService | None = None,
        queue: JobQueueService | None = None,
        redis: Redis | None = None,
        workspaces: WorkspaceRepository | None = None,
    ) -> None:
        self._settings = settings
        self._rate_limiter = rate_limiter
        self._audit = audit
        self._storage = storage
        self._queue = queue
        self._redis = redis
        self._workspaces = workspaces or WorkspaceRepository()

    def _sign_cover_url(self, object_key: str | None) -> str | None:
        if not object_key or self._storage is None:
            return None
        presigned = self._storage.create_presigned_get(
            object_key=object_key,
            download_filename="cover.webp",
            content_type="image/webp",
            expires_in=self._settings.presign_get_ttl_seconds,
        )
        return presigned.url

    def _sign_avatar_url(self, object_key: str | None) -> str | None:
        if not object_key or self._storage is None:
            return None
        presigned = self._storage.create_presigned_get(
            object_key=object_key,
            download_filename="avatar.webp",
            content_type="image/webp",
            expires_in=self._settings.presign_get_ttl_seconds,
        )
        return presigned.url

    def _to_workspace_out(
        self,
        ws: Workspace,
        member: WorkspaceMember,
        member_count: int,
    ) -> WorkspaceSummaryOut:
        return WorkspaceSummaryOut(
            id=ws.id,
            name=ws.name,
            slug=ws.slug,
            workspace_type=cast(WorkspaceType, ws.workspace_type),
            description=ws.description,
            timezone=ws.timezone,
            cover_url=self._sign_cover_url(ws.cover_object_key),
            allow_cross_workspace_matching=ws.allow_cross_workspace_matching,
            default_ai_flag_threshold=ws.default_ai_flag_threshold,
            default_similarity_flag_threshold=ws.default_similarity_flag_threshold,
            retention_days=ws.retention_days,
            my_role=cast(WorkspaceRoleLiteral, member.role),
            my_is_owner=member.is_owner,
            member_count=member_count,
            created_at=ws.created_at,
            updated_at=ws.updated_at,
        )

    def _to_member_out(self, member: WorkspaceMember, user: User) -> WorkspaceMemberOut:
        return WorkspaceMemberOut(
            user_id=member.user_id,
            email=user.email,
            display_name=user.display_name,
            avatar_url=self._sign_avatar_url(user.avatar_object_key),
            role=cast(WorkspaceRoleLiteral, member.role),
            is_owner=member.is_owner,
            joined_at=member.created_at,
        )

    def _to_invite_out(
        self, invite: WorkspaceInvite, *, plaintext_code: str | None = None
    ) -> WorkspaceInviteOut:
        return WorkspaceInviteOut(
            id=invite.id,
            workspace_id=invite.workspace_id,
            invite_type=cast(InviteTypeLiteral, invite.invite_type),
            target_email=invite.target_email,
            code_hint=invite.code_hint,
            role=cast(WorkspaceRoleLiteral, invite.role),
            max_uses=invite.max_uses,
            use_count=invite.use_count,
            expires_at=invite.expires_at,
            revoked_at=invite.revoked_at,
            created_at=invite.created_at,
            invite_code=plaintext_code,
        )

    async def _resolve_new_slug(
        self, session: AsyncSession, *, requested_slug: str | None, name: str
    ) -> str:
        if requested_slug is not None:
            if await self._workspaces.slug_exists(session, requested_slug):
                raise AppError(
                    status_code=HTTPStatus.CONFLICT,
                    code="WORKSPACE_SLUG_CONFLICT",
                    message="Slug của không gian làm việc đã tồn tại.",
                )
            return requested_slug

        base = fold_slug_from_name(name)
        candidate = base
        for _ in range(5):
            if not await self._workspaces.slug_exists(session, candidate):
                return candidate
            suffix = secrets.token_hex(3)
            candidate = f"{base[:72].rstrip('-')}-{suffix}"
        return f"{base[:64].rstrip('-')}-{secrets.token_hex(4)}"

    async def list_workspaces(
        self, session: AsyncSession, *, scope: AccessScope
    ) -> WorkspaceListResponse:
        """List all non-archived workspaces where caller is an active member."""
        rows = await self._workspaces.list_for_user(session, scope=scope)
        items = [self._to_workspace_out(ws, member, cnt) for ws, member, cnt in rows]
        return WorkspaceListResponse(items=items)

    async def create_workspace(
        self,
        session: AsyncSession,
        *,
        user: User,
        payload: WorkspaceCreateRequest,
        ctx: RequestContext,
    ) -> WorkspaceSummaryOut:
        """Create workspace and assign creator as `reviewer` + `is_owner=True`."""
        if user.email_verified_at is None:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="EMAIL_VERIFICATION_REQUIRED",
                message="Vui lòng xác minh địa chỉ email trước khi tạo không gian làm việc.",
            )

        slug = await self._resolve_new_slug(session, requested_slug=payload.slug, name=payload.name)
        ws = Workspace(
            name=payload.name,
            slug=slug,
            workspace_type=payload.workspace_type,
            description=payload.description,
            timezone=payload.timezone,
            allow_cross_workspace_matching=payload.allow_cross_workspace_matching,
            default_ai_flag_threshold=payload.default_ai_flag_threshold,
            default_similarity_flag_threshold=payload.default_similarity_flag_threshold,
            retention_days=payload.retention_days,
            created_by=user.id,
        )
        try:
            async with session.begin_nested():
                await self._workspaces.add_workspace(session, ws)
                owner_member = WorkspaceMember(
                    workspace_id=ws.id,
                    user_id=user.id,
                    role="reviewer",
                    is_owner=True,
                )
                await self._workspaces.add_member(session, owner_member)
        except IntegrityError as exc:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="WORKSPACE_SLUG_CONFLICT",
                message="Slug của không gian làm việc đã tồn tại.",
            ) from exc

        await self._record_ws_audit(
            session,
            actor_user_id=user.id,
            workspace_id=ws.id,
            event_type="workspace.created",
            resource_type="workspace",
            resource_id=ws.id,
            ctx=ctx,
            after={"name": ws.name, "slug": ws.slug, "workspace_type": ws.workspace_type},
        )
        return self._to_workspace_out(ws, owner_member, 1)

    async def get_workspace(
        self, session: AsyncSession, *, scope: AccessScope
    ) -> WorkspaceSummaryOut:
        """Fetch active workspace detail scoped to caller membership."""
        detail = await self._workspaces.get_scoped_detail(session, scope=scope)
        if detail is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
            )
        ws, member, cnt = detail
        return self._to_workspace_out(ws, member, cnt)

    async def update_workspace(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        payload: WorkspaceUpdateRequest,
        ctx: RequestContext,
    ) -> WorkspaceSummaryOut:
        """Update workspace settings & emit `before`/`after` audit trail."""
        detail = await self._workspaces.get_scoped_detail(session, scope=scope)
        if detail is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
            )
        ws, member, cnt = detail
        fields = payload.model_fields_set
        before: dict[str, object] = {}
        after: dict[str, object] = {}

        for attr in (
            "name",
            "workspace_type",
            "description",
            "timezone",
            "allow_cross_workspace_matching",
            "default_ai_flag_threshold",
            "default_similarity_flag_threshold",
            "retention_days",
        ):
            if attr in fields:
                new_val = getattr(payload, attr)
                if new_val is None and attr != "description":
                    continue
                old_val = getattr(ws, attr)
                if old_val != new_val:
                    before[attr] = old_val
                    after[attr] = new_val
                    setattr(ws, attr, new_val)

        if after:
            await self._record_ws_audit(
                session,
                actor_user_id=actor.id,
                workspace_id=ws.id,
                event_type="workspace.updated",
                resource_type="workspace",
                resource_id=ws.id,
                ctx=ctx,
                before=before,
                after=after,
            )
            await self._workspaces.refresh_workspace(session, ws)
            if "allow_cross_workspace_matching" in after:
                await bump_workspace_corpus_version(
                    self._redis, workspace_id=ws.id, include_cross_global=True
                )
        return self._to_workspace_out(ws, member, cnt)

    async def archive_workspace(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        ctx: RequestContext,
    ) -> None:
        """Soft-archive a workspace (Owner only) and record audit event."""
        detail = await self._workspaces.get_scoped_detail(session, scope=scope)
        if detail is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
            )
        ws, _, _ = detail
        ws.archived_at = datetime.now(UTC)
        await self._record_ws_audit(
            session,
            actor_user_id=actor.id,
            workspace_id=ws.id,
            event_type="workspace.archived",
            resource_type="workspace",
            resource_id=ws.id,
            ctx=ctx,
            before={"archived_at": None},
            after={"archived_at": ws.archived_at.isoformat()},
        )

    def init_cover_upload(
        self, *, scope: AccessScope, payload: CoverInitRequest
    ) -> CoverInitResponse:
        """Issue short-lived presigned PUT for server-generated workspace cover key."""
        if self._storage is None or scope.workspace_id is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
            )
        if payload.size_bytes > self._settings.workspace_cover_max_bytes:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="INVALID_COVER_FILE",
                message="Ảnh bìa vượt quá giới hạn dung lượng cho phép.",
            )
        raw_key = f"workspaces/{scope.workspace_id}/cover/raw/{uuid.uuid4().hex}"
        presigned = self._storage.create_presigned_put(
            object_key=raw_key,
            content_type=payload.content_type,
            content_length=payload.size_bytes,
            expires_in=self._settings.presign_put_ttl_seconds,
        )
        return CoverInitResponse(
            object_key=raw_key,
            upload_url=presigned.url,
            headers=presigned.headers,
            expires_at=presigned.expires_at,
        )

    async def complete_cover_upload(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        raw_object_key: str,
        ctx: RequestContext,
    ) -> tuple[AcceptedMessageResponse, str]:
        """Validate uploaded cover object prefix & size, returning key to enqueue."""
        if self._storage is None or scope.workspace_id is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài nguyên.",
            )
        ws_id = scope.workspace_id
        expected_prefix = f"workspaces/{ws_id}/cover/raw/"
        try:
            safe_key = validate_object_key(raw_object_key)
        except ValueError as exc:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài nguyên.",
            ) from exc
        if not safe_key.startswith(expected_prefix):
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài nguyên.",
            )
        head = await self._storage.head_object(safe_key)
        if head is None:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="UPLOAD_INCOMPLETE",
                message="Quá trình tải tệp lên chưa hoàn tất.",
            )
        if head.size < 100 or head.size > self._settings.workspace_cover_max_bytes:
            await self._storage.delete_object(safe_key)
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="INVALID_COVER_FILE",
                message="Ảnh bìa không hợp lệ hoặc vượt quá giới hạn 2 MB.",
            )
        await self._record_ws_audit(
            session,
            actor_user_id=actor.id,
            workspace_id=ws_id,
            event_type="workspace.cover.upload_completed",
            resource_type="workspace",
            resource_id=ws_id,
            ctx=ctx,
        )
        return (
            AcceptedMessageResponse(
                status="accepted",
                message="Ảnh bìa đang được xử lý làm sạch siêu dữ liệu.",
            ),
            safe_key,
        )

    async def enqueue_cover_job(
        self, *, workspace_id: uuid.UUID, actor_user_id: uuid.UUID, raw_object_key: str
    ) -> None:
        """Dispatch raw cover image to `analysis` queue after commit."""
        if self._queue is not None:
            await self._queue.enqueue_workspace_cover_processing(
                workspace_id=str(workspace_id),
                actor_user_id=str(actor_user_id),
                raw_object_key=raw_object_key,
            )

    async def delete_cover(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        ctx: RequestContext,
    ) -> None:
        """Delete workspace cover image from object storage and DB."""
        detail = await self._workspaces.get_scoped_detail(session, scope=scope)
        if detail is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
            )
        ws, _, _ = detail
        old_key = ws.cover_object_key
        ws.cover_object_key = None
        if old_key and self._storage is not None:
            await self._storage.delete_object(old_key)
        await self._record_ws_audit(
            session,
            actor_user_id=actor.id,
            workspace_id=ws.id,
            event_type="workspace.cover.deleted",
            resource_type="workspace",
            resource_id=ws.id,
            ctx=ctx,
        )

    async def list_members(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        role_filter: WorkspaceRoleLiteral | None,
        q: str | None,
        limit: int,
        offset: int,
    ) -> PaginatedWorkspaceMembers:
        """Return paginated workspace member directory filtered by role/search."""
        rows, total = await self._workspaces.list_members(
            session,
            scope=scope,
            role_filter=role_filter,
            search_query=q,
            limit=limit,
            offset=offset,
        )
        return PaginatedWorkspaceMembers(
            items=[self._to_member_out(member, user) for member, user in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def update_member_role(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        target_user_id: uuid.UUID,
        new_role: WorkspaceRoleLiteral,
        ctx: RequestContext,
    ) -> WorkspaceMemberOut:
        """Change member role with owner lock protecting against demoting sole owner."""
        ws_id = _require_scope_ws_id(scope)
        owners = await self._workspaces.lock_owners_for_update(session, scope=scope)
        target = await self._workspaces.get_member_for_update(
            session, scope=scope, target_user_id=target_user_id
        )
        if target is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy thành viên trong không gian làm việc.",
            )
        if target.is_owner and not scope.is_workspace_owner:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Chỉ chủ sở hữu mới có quyền thay đổi vai trò của chủ sở hữu.",
            )
        if target.is_owner and new_role != "reviewer":
            if len(owners) <= 1:
                raise AppError(
                    status_code=HTTPStatus.CONFLICT,
                    code="LAST_OWNER_CANNOT_LEAVE",
                    message="Không thể hạ quyền chủ sở hữu cuối cùng của không gian làm việc.",
                )
            target.is_owner = False

        before = {"role": target.role, "is_owner": target.is_owner}
        target.role = new_role
        after = {"role": target.role, "is_owner": target.is_owner}
        await self._record_ws_audit(
            session,
            actor_user_id=actor.id,
            workspace_id=ws_id,
            event_type="workspace.member.role_updated",
            resource_type="workspace_member",
            resource_id=target.id,
            ctx=ctx,
            before=before,
            after=after,
        )
        loaded = await self._workspaces.get_member(
            session, scope=scope, target_user_id=target_user_id
        )
        if loaded is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy thành viên trong không gian làm việc.",
            )
        return self._to_member_out(loaded[0], loaded[1])

    async def remove_member(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        target_user_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Remove a member from workspace while protecting owners & last owner."""
        ws_id = _require_scope_ws_id(scope)
        owners = await self._workspaces.lock_owners_for_update(session, scope=scope)
        target = await self._workspaces.get_member_for_update(
            session, scope=scope, target_user_id=target_user_id
        )
        if target is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy thành viên trong không gian làm việc.",
            )
        if target.is_owner and not scope.is_workspace_owner:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Chỉ chủ sở hữu mới có quyền xóa chủ sở hữu khác.",
            )
        if target.is_owner and len(owners) <= 1:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="LAST_OWNER_CANNOT_LEAVE",
                message="Không thể xóa chủ sở hữu cuối cùng của không gian làm việc.",
            )
        target_id = target.id
        old_role = target.role
        await self._workspaces.delete_member(session, target)
        await self._record_ws_audit(
            session,
            actor_user_id=actor.id,
            workspace_id=ws_id,
            event_type="workspace.member.removed",
            resource_type="workspace_member",
            resource_id=target_id,
            ctx=ctx,
            before={"user_id": str(target_user_id), "role": old_role},
        )

    async def leave_workspace(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        user: User,
        ctx: RequestContext,
    ) -> None:
        """Allow current user to leave workspace unless they are the sole owner."""
        ws_id = _require_scope_ws_id(scope)
        owners = await self._workspaces.lock_owners_for_update(session, scope=scope)
        member = await self._workspaces.get_member_for_update(
            session, scope=scope, target_user_id=user.id
        )
        if member is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
            )
        if member.is_owner and len(owners) <= 1:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="LAST_OWNER_CANNOT_LEAVE",
                message="Chủ sở hữu cuối cùng cần chuyển quyền trước khi rời không gian làm việc.",
            )
        member_id = member.id
        old_role = member.role
        await self._workspaces.delete_member(session, member)
        await self._record_ws_audit(
            session,
            actor_user_id=user.id,
            workspace_id=ws_id,
            event_type="workspace.member.left",
            resource_type="workspace_member",
            resource_id=member_id,
            ctx=ctx,
            before={"role": old_role},
        )

    async def transfer_ownership(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        target_user_id: uuid.UUID,
        ctx: RequestContext,
    ) -> WorkspaceMemberOut:
        """Transfer `is_owner` atomically from current owner to an existing `reviewer`."""
        ws_id = _require_scope_ws_id(scope)
        if target_user_id == actor.id:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="VALIDATION_ERROR",
                message="Không thể tự chuyển quyền chủ sở hữu cho chính mình.",
            )
        await self._workspaces.lock_owners_for_update(session, scope=scope)
        actor_member = await self._workspaces.get_member_for_update(
            session, scope=scope, target_user_id=actor.id
        )
        target_member = await self._workspaces.get_member_for_update(
            session, scope=scope, target_user_id=target_user_id
        )
        if actor_member is None or target_member is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy thành viên nhận quyền chủ sở hữu.",
            )
        if not actor_member.is_owner:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Chỉ chủ sở hữu hiện tại mới được chuyển quyền.",
            )
        if target_member.role != "reviewer":
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="VALIDATION_ERROR",
                message="Người nhận quyền chủ sở hữu phải đang giữ vai trò reviewer.",
            )
        actor_member.is_owner = False
        target_member.is_owner = True
        await self._record_ws_audit(
            session,
            actor_user_id=actor.id,
            workspace_id=ws_id,
            event_type="workspace.ownership.transferred",
            resource_type="workspace",
            resource_id=ws_id,
            ctx=ctx,
            before={"owner_user_id": str(actor.id)},
            after={"owner_user_id": str(target_user_id)},
        )
        loaded = await self._workspaces.get_member(
            session, scope=scope, target_user_id=target_user_id
        )
        if loaded is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy thành viên nhận quyền chủ sở hữu.",
            )
        return self._to_member_out(loaded[0], loaded[1])

    async def create_invite(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        payload: WorkspaceInviteCreateRequest,
        ctx: RequestContext,
    ) -> tuple[WorkspaceInviteOut, tuple[OutgoingEmail, ...]]:
        """Create email or shareable code invitation scoped strictly to `scope.workspace_id`."""
        detail = await self._workspaces.get_scoped_detail(session, scope=scope)
        if detail is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
            )
        ws, _, _ = detail
        now = datetime.now(UTC)
        emails: tuple[OutgoingEmail, ...] = ()
        plaintext_code: str | None = None

        if payload.invite_type == "email":
            invite, emails = await self._create_email_invite(
                session, ws=ws, actor=actor, payload=payload, now=now, ctx=ctx
            )
        else:
            invite, plaintext_code = await self._create_code_invite(
                session, scope=scope, ws=ws, actor=actor, payload=payload, now=now
            )

        await self._record_ws_audit(
            session,
            actor_user_id=actor.id,
            workspace_id=ws.id,
            event_type="workspace.invite.created",
            resource_type="workspace_invite",
            resource_id=invite.id,
            ctx=ctx,
            after={
                "invite_type": invite.invite_type,
                "role": invite.role,
                "max_uses": invite.max_uses,
            },
        )
        return self._to_invite_out(invite, plaintext_code=plaintext_code), emails

    async def _create_email_invite(
        self,
        session: AsyncSession,
        *,
        ws: Workspace,
        actor: User,
        payload: WorkspaceInviteCreateRequest,
        now: datetime,
        ctx: RequestContext,
    ) -> tuple[WorkspaceInvite, tuple[OutgoingEmail, ...]]:
        target_email = payload.target_email
        if not target_email:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="VALIDATION_ERROR",
                message="Vui lòng nhập email người nhận cho lời mời qua email.",
            )
        raw_token = generate_opaque_token()
        invite = WorkspaceInvite(
            workspace_id=ws.id,
            invite_type="email",
            target_email=target_email,
            token_or_code_hash=hash_opaque_token(raw_token),
            code_hint=None,
            role=payload.role,
            max_uses=1,
            use_count=0,
            expires_at=now + timedelta(days=self._settings.workspace_invite_email_ttl_days),
            created_by=actor.id,
        )
        await self._workspaces.add_invite(session, invite)
        inviter_label = actor.display_name or actor.email
        mail = build_workspace_invite_email(
            to_email=target_email,
            workspace_name=ws.name,
            inviter_name=inviter_label,
            role=payload.role,
            raw_token=raw_token,
            public_origin=self._settings.public_origin,
            locale=ctx.locale or actor.locale,
            ttl_days=self._settings.workspace_invite_email_ttl_days,
        )
        return invite, (mail,)

    async def _create_code_invite(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        ws: Workspace,
        actor: User,
        payload: WorkspaceInviteCreateRequest,
        now: datetime,
    ) -> tuple[WorkspaceInvite, str]:
        if payload.revoke_existing_codes:
            await self._workspaces.revoke_active_codes(session, scope=scope, revoked_at=now)
        raw_code, formatted_code, code_hint = generate_invite_code()
        default_ttl = self._settings.workspace_invite_code_default_ttl_hours
        ttl_hours = payload.expires_in_hours or default_ttl
        invite = WorkspaceInvite(
            workspace_id=ws.id,
            invite_type="code",
            target_email=None,
            token_or_code_hash=hash_opaque_token(raw_code),
            code_hint=code_hint,
            role=payload.role,
            max_uses=payload.max_uses,
            use_count=0,
            expires_at=now + timedelta(hours=ttl_hours),
            created_by=actor.id,
        )
        await self._workspaces.add_invite(session, invite)
        return invite, formatted_code

    async def list_invites(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        include_inactive: bool,
    ) -> WorkspaceInviteListResponse:
        """List workspace invitations (hashes never returned; `invite_code` always None)."""
        rows = await self._workspaces.list_invites(
            session,
            scope=scope,
            include_inactive=include_inactive,
            now=datetime.now(UTC),
        )
        return WorkspaceInviteListResponse(items=[self._to_invite_out(row) for row in rows])

    async def revoke_invite(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        invite_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Revoke an existing invitation inside `scope.workspace_id`."""
        ws_id = _require_scope_ws_id(scope)
        invite = await self._workspaces.get_invite_by_id_scoped(
            session, scope=scope, invite_id=invite_id
        )
        if invite is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy lời mời.",
            )
        if invite.revoked_at is None:
            invite.revoked_at = datetime.now(UTC)
            await self._record_ws_audit(
                session,
                actor_user_id=actor.id,
                workspace_id=ws_id,
                event_type="workspace.invite.revoked",
                resource_type="workspace_invite",
                resource_id=invite.id,
                ctx=ctx,
            )

    async def rotate_invite_code(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        invite_id: uuid.UUID,
        ctx: RequestContext,
    ) -> WorkspaceInviteOut:
        """Revoke old code invite & replace atomically with freshly generated code."""
        ws_id = _require_scope_ws_id(scope)
        old = await self._workspaces.get_invite_by_id_scoped(
            session, scope=scope, invite_id=invite_id
        )
        if old is None or old.invite_type != "code":
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy mã mời.",
            )
        now = datetime.now(UTC)
        old.revoked_at = now
        remaining = max(timedelta(hours=1), old.expires_at - now)
        raw_code, formatted_code, code_hint = generate_invite_code()
        fresh = WorkspaceInvite(
            workspace_id=ws_id,
            invite_type="code",
            target_email=None,
            token_or_code_hash=hash_opaque_token(raw_code),
            code_hint=code_hint,
            role=old.role,
            max_uses=old.max_uses,
            use_count=0,
            expires_at=now + remaining,
            created_by=actor.id,
        )
        await self._workspaces.add_invite(session, fresh)
        await self._record_ws_audit(
            session,
            actor_user_id=actor.id,
            workspace_id=ws_id,
            event_type="workspace.invite.rotated",
            resource_type="workspace_invite",
            resource_id=fresh.id,
            ctx=ctx,
            before={"revoked_invite_id": str(old.id)},
            after={"new_invite_id": str(fresh.id)},
        )
        return self._to_invite_out(fresh, plaintext_code=formatted_code)

    async def _enforce_accept_rate_limit(self, *, user: User, ctx: RequestContext) -> None:
        window = self._settings.workspace_invite_accept_window_seconds
        user_limit = self._settings.workspace_invite_accept_limit
        ip_limit = user_limit * 5
        for ns, ident, cap in (
            ("ws_invite_ip", ctx.ip_address or "unknown", ip_limit),
            ("ws_invite_user", str(user.id), user_limit),
        ):
            res = await self._rate_limiter.check_rate_limit(
                namespace=ns, identifier=ident, limit=cap, window_seconds=window
            )
            if not res.allowed:
                raise AppError(
                    status_code=HTTPStatus.TOO_MANY_REQUESTS,
                    code="RATE_LIMITED",
                    message="Quá nhiều lần thử mã mời, vui lòng đợi rồi thử lại.",
                    headers={"Retry-After": str(res.retry_after_seconds)},
                )

    async def _precheck_invite_claim(
        self,
        session: AsyncSession,
        *,
        user: User,
        secret_hash: str,
        now: datetime,
    ) -> None:
        pre = await self._workspaces.get_invite_by_hash(session, token_or_code_hash=secret_hash)
        if (
            pre is None
            or pre.revoked_at is not None
            or pre.expires_at <= now
            or pre.use_count >= pre.max_uses
        ):
            return
        if (
            pre.invite_type == "email"
            and pre.target_email
            and pre.target_email.lower() != user.email.lower()
        ):
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="INVITE_EMAIL_MISMATCH",
                message="Lời mời email này được gửi cho địa chỉ email khác.",
            )
        existing_member = await self._workspaces.get_membership_by_user(
            session, workspace_id=pre.workspace_id, user_id=user.id
        )
        if existing_member is not None:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="ALREADY_WORKSPACE_MEMBER",
                message="Bạn đã là thành viên của không gian làm việc này.",
            )

    async def _finalize_joined_member(
        self,
        session: AsyncSession,
        *,
        user: User,
        claimed: WorkspaceInvite,
        ctx: RequestContext,
    ) -> tuple[AcceptInviteResponse, tuple[OutgoingEmail, ...]]:
        member = WorkspaceMember(
            workspace_id=claimed.workspace_id,
            user_id=user.id,
            role=claimed.role,
            is_owner=False,
        )
        try:
            async with session.begin_nested():
                await self._workspaces.add_member(session, member)
        except IntegrityError as exc:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="ALREADY_WORKSPACE_MEMBER",
                message="Bạn đã là thành viên của không gian làm việc này.",
            ) from exc

        detail = await self._workspaces.get_scoped_detail(
            session,
            scope=AccessScope(
                actor_id=user.id,
                system_role="user",
                workspace_id=claimed.workspace_id,
                workspace_role=cast(WorkspaceRoleLiteral, claimed.role),
                is_workspace_owner=False,
            ),
        )
        if detail is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
            )
        ws, saved_member, member_count = detail
        await self._record_ws_audit(
            session,
            actor_user_id=user.id,
            workspace_id=ws.id,
            event_type="workspace.invite.accepted",
            resource_type="workspace_member",
            resource_id=saved_member.id,
            ctx=ctx,
            after={"invite_id": str(claimed.id), "role": saved_member.role},
        )
        welcome_mail = build_workspace_joined_email(
            to_email=user.email,
            workspace_name=ws.name,
            workspace_id=str(ws.id),
            role=saved_member.role,
            public_origin=self._settings.public_origin,
            locale=user.locale or ctx.locale,
        )
        return (
            AcceptInviteResponse(
                workspace=self._to_workspace_out(ws, saved_member, member_count),
                joined_role=cast(WorkspaceRoleLiteral, saved_member.role),
            ),
            (welcome_mail,),
        )

    async def accept_invite(
        self,
        session: AsyncSession,
        *,
        user: User,
        payload: AcceptInviteRequest,
        ctx: RequestContext,
    ) -> tuple[AcceptInviteResponse, tuple[OutgoingEmail, ...]]:
        """Rate-limited atomic claim of email token or invite code (`409` on exhaustion/race)."""
        await self._enforce_accept_rate_limit(user=user, ctx=ctx)
        raw_secret = payload.token if payload.token is not None else payload.code
        if not raw_secret:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="VALIDATION_ERROR",
                message="Vui lòng cung cấp token hoặc mã mời hợp lệ.",
            )
        now = datetime.now(UTC)
        secret_hash = hash_opaque_token(raw_secret)
        await self._precheck_invite_claim(session, user=user, secret_hash=secret_hash, now=now)
        claimed = await self._workspaces.atomic_claim_invite(
            session,
            token_or_code_hash=secret_hash,
            actor_email=user.email,
            now=now,
        )
        if claimed is None:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="INVITE_EXHAUSTED_OR_EXPIRED",
                message="Mã mời hoặc liên kết mời không hợp lệ, đã hết hạn hoặc hết lượt.",
            )
        return await self._finalize_joined_member(session, user=user, claimed=claimed, ctx=ctx)

    async def dispatch_emails(self, emails: tuple[OutgoingEmail, ...]) -> None:
        """Dispatch queued workspace invite/welcome emails after commit."""
        await dispatch_outgoing_emails(self._queue, emails)

    async def _record_ws_audit(
        self,
        session: AsyncSession,
        *,
        actor_user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        event_type: str,
        resource_type: str,
        resource_id: uuid.UUID,
        ctx: RequestContext,
        before: Mapping[str, object] | None = None,
        after: Mapping[str, object] | None = None,
    ) -> None:
        meta: dict[str, object] = {"workspace_id": str(workspace_id)}
        if before is not None:
            meta["before"] = dict(before)
        if after is not None:
            meta["after"] = dict(after)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor_user_id,
                event_type=event_type,
                resource_type=resource_type,
                resource_id=resource_id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata=meta,
            ),
        )
