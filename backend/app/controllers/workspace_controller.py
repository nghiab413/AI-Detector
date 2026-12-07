"""Layer 2: Workspace, Member, Ownership & Invite controller."""

import uuid

from fastapi import Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.domain_errors import AppError
from app.core.policy import AccessScope
from app.models.user import User
from app.schemas.user import AcceptedMessageResponse
from app.schemas.workspace import (
    AcceptInviteRequest,
    AcceptInviteResponse,
    CoverCompleteRequest,
    CoverInitRequest,
    CoverInitResponse,
    PaginatedWorkspaceMembers,
    TransferOwnershipRequest,
    UpdateMemberRoleRequest,
    WorkspaceCreateRequest,
    WorkspaceInviteCreateRequest,
    WorkspaceInviteListResponse,
    WorkspaceInviteOut,
    WorkspaceListResponse,
    WorkspaceMemberOut,
    WorkspaceRoleLiteral,
    WorkspaceSummaryOut,
    WorkspaceUpdateRequest,
)
from app.services.auth import RequestContext
from app.services.workspaces import WorkspaceService


class WorkspaceController:
    """Orchestrate WorkspaceService calls, transaction boundaries, and async dispatches."""

    def __init__(self, *, session: AsyncSession, service: WorkspaceService) -> None:
        self._session = session
        self._service = service

    async def list_workspaces(self, *, scope: AccessScope) -> WorkspaceListResponse:
        """List non-archived workspaces visible to the authenticated user."""
        return await self._service.list_workspaces(self._session, scope=scope)

    async def create_workspace(
        self,
        *,
        user: User,
        payload: WorkspaceCreateRequest,
        ctx: RequestContext,
    ) -> WorkspaceSummaryOut:
        """Create a new workspace and assign creator as owner (`reviewer`)."""
        try:
            out = await self._service.create_workspace(
                self._session, user=user, payload=payload, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def get_workspace(self, *, scope: AccessScope) -> WorkspaceSummaryOut:
        """Fetch scoped workspace detail."""
        return await self._service.get_workspace(self._session, scope=scope)

    async def update_workspace(
        self,
        *,
        scope: AccessScope,
        actor: User,
        payload: WorkspaceUpdateRequest,
        ctx: RequestContext,
    ) -> WorkspaceSummaryOut:
        """Update workspace settings cleanly and commit audit log."""
        try:
            out = await self._service.update_workspace(
                self._session, scope=scope, actor=actor, payload=payload, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def archive_workspace(
        self,
        *,
        scope: AccessScope,
        actor: User,
        ctx: RequestContext,
    ) -> Response:
        """Soft-archive workspace (Owner only)."""
        try:
            await self._service.archive_workspace(self._session, scope=scope, actor=actor, ctx=ctx)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    def init_cover_upload(
        self, *, scope: AccessScope, payload: CoverInitRequest
    ) -> CoverInitResponse:
        """Issue short-lived presigned PUT URL for workspace cover upload."""
        return self._service.init_cover_upload(scope=scope, payload=payload)

    async def complete_cover_upload(
        self,
        *,
        scope: AccessScope,
        actor: User,
        payload: CoverCompleteRequest,
        ctx: RequestContext,
    ) -> AcceptedMessageResponse:
        """Confirm raw cover upload, commit audit, & enqueue sanitization job."""
        try:
            resp, safe_key = await self._service.complete_cover_upload(
                self._session,
                scope=scope,
                actor=actor,
                raw_object_key=payload.object_key,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        if scope.workspace_id is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
            )
        await self._service.enqueue_cover_job(
            workspace_id=scope.workspace_id,
            actor_user_id=actor.id,
            raw_object_key=safe_key,
        )
        return resp

    async def delete_cover(
        self, *, scope: AccessScope, actor: User, ctx: RequestContext
    ) -> Response:
        """Delete workspace cover image."""
        try:
            await self._service.delete_cover(self._session, scope=scope, actor=actor, ctx=ctx)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    async def list_members(
        self,
        *,
        scope: AccessScope,
        role_filter: WorkspaceRoleLiteral | None,
        q: str | None,
        limit: int,
        offset: int,
    ) -> PaginatedWorkspaceMembers:
        """List workspace members with optional role and text filter."""
        return await self._service.list_members(
            self._session,
            scope=scope,
            role_filter=role_filter,
            q=q,
            limit=limit,
            offset=offset,
        )

    async def update_member_role(
        self,
        *,
        scope: AccessScope,
        actor: User,
        target_user_id: uuid.UUID,
        payload: UpdateMemberRoleRequest,
        ctx: RequestContext,
    ) -> WorkspaceMemberOut:
        """Update workspace member role while protecting sole owner."""
        try:
            out = await self._service.update_member_role(
                self._session,
                scope=scope,
                actor=actor,
                target_user_id=target_user_id,
                new_role=payload.role,
                ctx=ctx,
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def remove_member(
        self,
        *,
        scope: AccessScope,
        actor: User,
        target_user_id: uuid.UUID,
        ctx: RequestContext,
    ) -> Response:
        """Remove target member while protecting owners."""
        try:
            await self._service.remove_member(
                self._session,
                scope=scope,
                actor=actor,
                target_user_id=target_user_id,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    async def leave_workspace(
        self, *, scope: AccessScope, user: User, ctx: RequestContext
    ) -> Response:
        """Leave workspace unless caller is the sole remaining owner."""
        try:
            await self._service.leave_workspace(self._session, scope=scope, user=user, ctx=ctx)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    async def transfer_ownership(
        self,
        *,
        scope: AccessScope,
        actor: User,
        payload: TransferOwnershipRequest,
        ctx: RequestContext,
    ) -> WorkspaceMemberOut:
        """Transfer ownership to an existing `reviewer` in the workspace."""
        try:
            out = await self._service.transfer_ownership(
                self._session,
                scope=scope,
                actor=actor,
                target_user_id=payload.target_user_id,
                ctx=ctx,
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def create_invite(
        self,
        *,
        scope: AccessScope,
        actor: User,
        payload: WorkspaceInviteCreateRequest,
        ctx: RequestContext,
    ) -> WorkspaceInviteOut:
        """Create email/code invite and enqueue invitation email post-commit."""
        try:
            out, pending_emails = await self._service.create_invite(
                self._session, scope=scope, actor=actor, payload=payload, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        await self._service.dispatch_emails(pending_emails)
        return out

    async def list_invites(
        self, *, scope: AccessScope, include_inactive: bool
    ) -> WorkspaceInviteListResponse:
        """List workspace invitations cleanly."""
        return await self._service.list_invites(
            self._session, scope=scope, include_inactive=include_inactive
        )

    async def revoke_invite(
        self,
        *,
        scope: AccessScope,
        actor: User,
        invite_id: uuid.UUID,
        ctx: RequestContext,
    ) -> Response:
        """Revoke invitation by ID within workspace."""
        try:
            await self._service.revoke_invite(
                self._session, scope=scope, actor=actor, invite_id=invite_id, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    async def rotate_invite_code(
        self,
        *,
        scope: AccessScope,
        actor: User,
        invite_id: uuid.UUID,
        ctx: RequestContext,
    ) -> WorkspaceInviteOut:
        """Rotate shareable invite code cleanly."""
        try:
            out = await self._service.rotate_invite_code(
                self._session, scope=scope, actor=actor, invite_id=invite_id, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def accept_invite(
        self,
        *,
        user: User,
        payload: AcceptInviteRequest,
        ctx: RequestContext,
    ) -> AcceptInviteResponse:
        """Atomically claim invite token/code and join target workspace."""
        try:
            resp, pending_emails = await self._service.accept_invite(
                self._session, user=user, payload=payload, ctx=ctx
            )
            await self._session.commit()
        except AppError:
            await self._session.rollback()
            raise
        except Exception:
            await self._session.rollback()
            raise
        await self._service.dispatch_emails(pending_emails)
        return resp
