"""WorkspaceAccessService — resolves ActorContext and user memberships for controllers."""

import uuid
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope, ActorContext, SystemRole, WorkspaceRole
from app.models.user import User
from app.repositories.workspace_access_repository import WorkspaceAccessRepository
from app.schemas.user import WorkspaceMembershipSummary


class WorkspaceAccessService:
    """HTTP-agnostic service resolving workspace membership context for Policy Engine."""

    def __init__(self, *, access_repo: WorkspaceAccessRepository | None = None) -> None:
        self._access = access_repo or WorkspaceAccessRepository()

    async def resolve_actor_context(
        self,
        session: AsyncSession,
        *,
        user: User,
        workspace_id: uuid.UUID | None = None,
    ) -> ActorContext:
        """Build `ActorContext` for `user`, resolving workspace role from DB when needed."""
        sys_role = cast(SystemRole, user.system_role)
        if workspace_id is None:
            return ActorContext(user_id=user.id, system_role=sys_role)

        lookup_scope = AccessScope(
            actor_id=user.id,
            system_role=sys_role,
            workspace_id=workspace_id,
        )
        membership = await self._access.get_membership(session, scope=lookup_scope)
        if membership is None:
            return ActorContext(
                user_id=user.id,
                system_role=sys_role,
                workspace_id=None,
                workspace_role=None,
                is_workspace_owner=False,
            )
        return ActorContext(
            user_id=user.id,
            system_role=sys_role,
            workspace_id=membership.workspace_id,
            workspace_role=cast(WorkspaceRole, membership.role),
            is_workspace_owner=membership.is_owner,
        )

    async def list_memberships(
        self, session: AsyncSession, *, user: User
    ) -> list[WorkspaceMembershipSummary]:
        """Return all active workspace memberships for the authenticated user."""
        scope = AccessScope(
            actor_id=user.id,
            system_role=cast(SystemRole, user.system_role),
        )
        return await self._access.list_user_memberships(session, scope=scope)

    async def resolve_campaign_workspace_id(
        self, session: AsyncSession, *, campaign_id: uuid.UUID
    ) -> uuid.UUID | None:
        """Resolve active owning workspace ID for a campaign ID prior to RBAC checks."""
        return await self._access.resolve_campaign_workspace_id(session, campaign_id=campaign_id)

    async def resolve_document_workspace_id(
        self, session: AsyncSession, *, document_id: uuid.UUID
    ) -> uuid.UUID | None:
        """Resolve active owning workspace ID for a document ID prior to RBAC checks."""
        return await self._access.resolve_document_workspace_id(session, document_id=document_id)

    async def resolve_appeal_workspace_id(
        self, session: AsyncSession, *, appeal_id: uuid.UUID
    ) -> uuid.UUID | None:
        """Resolve active owning workspace ID for an appeal ID prior to RBAC checks."""
        return await self._access.resolve_appeal_workspace_id(session, appeal_id=appeal_id)

    async def resolve_note_workspace_id(
        self, session: AsyncSession, *, note_id: uuid.UUID
    ) -> uuid.UUID | None:
        """Resolve active owning workspace ID for a review note ID prior to RBAC checks."""
        return await self._access.resolve_note_workspace_id(session, note_id=note_id)

    async def resolve_export_workspace_id(
        self, session: AsyncSession, *, export_id: uuid.UUID
    ) -> uuid.UUID | None:
        """Resolve active owning workspace ID for an export artifact ID prior to RBAC checks."""
        return await self._access.resolve_export_workspace_id(session, export_id=export_id)
