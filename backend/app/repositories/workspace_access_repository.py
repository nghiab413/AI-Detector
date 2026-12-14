"""WorkspaceAccessRepository — loads workspace membership for Policy Engine & `/auth/me`."""

import uuid
from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope, WorkspaceRole
from app.models.campaign import Campaign
from app.models.document import Document
from app.models.review import Appeal, ReviewNote
from app.models.sharing_export_api import ExportArtifact
from app.models.workspace import Workspace, WorkspaceMember
from app.repositories.base import ScopedRepository
from app.schemas.user import WorkspaceMembershipSummary


class WorkspaceAccessRepository(ScopedRepository):
    """Read-only repository loading user workspace memberships for RBAC authorization."""

    async def get_membership(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
    ) -> WorkspaceMember | None:
        """Load the membership row for `(scope.actor_id, scope.workspace_id)`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(WorkspaceMember)
            .join(Workspace, Workspace.id == WorkspaceMember.workspace_id)
            .where(
                WorkspaceMember.user_id == checked.actor_id,
                WorkspaceMember.workspace_id == checked.workspace_id,
                Workspace.archived_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_user_memberships(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
    ) -> list[WorkspaceMembershipSummary]:
        """List all active workspace memberships for `scope.actor_id`."""
        checked = self.require_scope(scope)
        stmt = (
            select(
                WorkspaceMember.workspace_id,
                Workspace.name,
                Workspace.slug,
                WorkspaceMember.role,
                WorkspaceMember.is_owner,
            )
            .join(Workspace, Workspace.id == WorkspaceMember.workspace_id)
            .where(
                WorkspaceMember.user_id == checked.actor_id,
                Workspace.archived_at.is_(None),
            )
            .order_by(Workspace.name.asc())
        )
        rows = (await session.execute(stmt)).all()
        return [
            WorkspaceMembershipSummary(
                workspace_id=row[0],
                workspace_name=str(row[1]),
                workspace_slug=str(row[2]),
                role=cast(WorkspaceRole, str(row[3])),
                is_owner=bool(row[4]),
            )
            for row in rows
        ]

    async def resolve_campaign_workspace_id(
        self,
        session: AsyncSession,
        *,
        campaign_id: uuid.UUID,
    ) -> uuid.UUID | None:
        """Resolve non-archived workspace ID owning `campaign_id` for fail-closed RBAC."""
        stmt = (
            select(Campaign.workspace_id)
            .join(Workspace, Workspace.id == Campaign.workspace_id)
            .where(Campaign.id == campaign_id, Workspace.archived_at.is_(None))
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def resolve_document_workspace_id(
        self,
        session: AsyncSession,
        *,
        document_id: uuid.UUID,
    ) -> uuid.UUID | None:
        """Resolve active non-archived workspace ID owning `document_id` for fail-closed RBAC."""
        stmt = (
            select(Document.workspace_id)
            .join(Workspace, Workspace.id == Document.workspace_id)
            .where(
                Document.id == document_id,
                Document.deleted_at.is_(None),
                Workspace.archived_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def resolve_appeal_workspace_id(
        self,
        session: AsyncSession,
        *,
        appeal_id: uuid.UUID,
    ) -> uuid.UUID | None:
        """Resolve active non-archived workspace ID owning `appeal_id` for fail-closed RBAC."""
        stmt = (
            select(Appeal.workspace_id)
            .join(Workspace, Workspace.id == Appeal.workspace_id)
            .join(Document, Document.id == Appeal.document_id)
            .where(
                Appeal.id == appeal_id,
                Document.deleted_at.is_(None),
                Workspace.archived_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def resolve_note_workspace_id(
        self,
        session: AsyncSession,
        *,
        note_id: uuid.UUID,
    ) -> uuid.UUID | None:
        """Resolve active non-archived workspace ID owning `note_id` for fail-closed RBAC."""
        stmt = (
            select(ReviewNote.workspace_id)
            .join(Workspace, Workspace.id == ReviewNote.workspace_id)
            .join(Document, Document.id == ReviewNote.document_id)
            .where(
                ReviewNote.id == note_id,
                Document.deleted_at.is_(None),
                Workspace.archived_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def resolve_export_workspace_id(
        self,
        session: AsyncSession,
        *,
        export_id: uuid.UUID,
    ) -> uuid.UUID | None:
        """Resolve active non-archived workspace ID owning `export_id` for fail-closed RBAC."""
        stmt = (
            select(ExportArtifact.workspace_id)
            .join(Workspace, Workspace.id == ExportArtifact.workspace_id)
            .where(
                ExportArtifact.id == export_id,
                Workspace.archived_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()
