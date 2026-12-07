"""WorkspaceRepository — tenant-scoped query boundary for workspaces, members, and invites."""

import uuid
from datetime import datetime

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceInvite, WorkspaceMember
from app.repositories.base import ScopedRepository


class WorkspaceRepository(ScopedRepository):
    """Data-access layer for workspaces, members, ownership locks, and invites."""

    async def slug_exists(self, session: AsyncSession, slug: str) -> bool:
        """Check whether a workspace slug is already allocated globally."""
        stmt = select(Workspace.id).where(func.lower(Workspace.slug) == slug.lower()).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    async def get_by_id_raw(
        self, session: AsyncSession, workspace_id: uuid.UUID
    ) -> Workspace | None:
        """Load active (non-archived) workspace directly by ID for worker/system jobs."""
        stmt = select(Workspace).where(
            Workspace.id == workspace_id,
            Workspace.archived_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def add_workspace(self, session: AsyncSession, workspace: Workspace) -> Workspace:
        """Stage a new Workspace record into the current transaction without committing."""
        session.add(workspace)
        await session.flush()
        return workspace

    async def refresh_workspace(self, session: AsyncSession, workspace: Workspace) -> None:
        """Flush pending changes and refresh DB-generated timestamps cleanly in async."""
        await session.flush()
        await session.refresh(workspace)

    async def add_member(self, session: AsyncSession, member: WorkspaceMember) -> WorkspaceMember:
        """Stage a new WorkspaceMember record into the current transaction without committing."""
        session.add(member)
        await session.flush()
        return member

    async def delete_member(self, session: AsyncSession, member: WorkspaceMember) -> None:
        """Remove a WorkspaceMember record from the current transaction."""
        await session.delete(member)
        await session.flush()

    async def list_for_user(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
    ) -> list[tuple[Workspace, WorkspaceMember, int]]:
        """List non-archived workspaces joined by `scope.actor_id` with member counts."""
        checked = self.require_scope(scope)
        counts_subq = (
            select(
                WorkspaceMember.workspace_id.label("ws_id"),
                func.count(WorkspaceMember.id).label("member_count"),
            )
            .group_by(WorkspaceMember.workspace_id)
            .subquery()
        )
        stmt = (
            select(
                Workspace,
                WorkspaceMember,
                func.coalesce(counts_subq.c.member_count, 0),
            )
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .outerjoin(counts_subq, counts_subq.c.ws_id == Workspace.id)
            .where(
                WorkspaceMember.user_id == checked.actor_id,
                Workspace.archived_at.is_(None),
            )
            .order_by(Workspace.created_at.desc())
        )
        rows = (await session.execute(stmt)).all()
        return [(row[0], row[1], int(row[2])) for row in rows]

    async def get_scoped_detail(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
    ) -> tuple[Workspace, WorkspaceMember, int] | None:
        """Load non-archived workspace + caller membership + member count under AccessScope."""
        checked = self.require_scope(scope, require_workspace=True)
        count_subq = (
            select(func.count(WorkspaceMember.id))
            .where(WorkspaceMember.workspace_id == checked.workspace_id)
            .scalar_subquery()
        )
        stmt = (
            select(Workspace, WorkspaceMember, count_subq)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(
                Workspace.id == checked.workspace_id,
                Workspace.archived_at.is_(None),
                WorkspaceMember.user_id == checked.actor_id,
            )
        )
        row = (await session.execute(stmt)).one_or_none()
        if row is None:
            return None
        return (row[0], row[1], int(row[2] or 0))

    async def get_member_count(self, session: AsyncSession, *, scope: AccessScope) -> int:
        """Count active members inside `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(func.count(WorkspaceMember.id)).where(
            WorkspaceMember.workspace_id == checked.workspace_id
        )
        return int((await session.execute(stmt)).scalar_one() or 0)

    async def list_members(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        role_filter: str | None = None,
        search_query: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[tuple[WorkspaceMember, User]], int]:
        """List workspace members (paginated, optional role & search filter) strictly scoped."""
        checked = self.require_scope(scope, require_workspace=True)
        conditions = [
            WorkspaceMember.workspace_id == checked.workspace_id,
            User.is_active.is_(True),
        ]
        if role_filter is not None:
            conditions.append(WorkspaceMember.role == role_filter)
        if search_query:
            pattern = f"%{search_query.strip().lower()}%"
            conditions.append(
                or_(
                    func.lower(User.email).like(pattern),
                    func.lower(func.coalesce(User.display_name, "")).like(pattern),
                )
            )
        where_clause = and_(*conditions)
        total = int(
            (
                await session.execute(
                    select(func.count(WorkspaceMember.id))
                    .join(User, User.id == WorkspaceMember.user_id)
                    .where(where_clause)
                )
            ).scalar_one()
            or 0
        )
        stmt = (
            select(WorkspaceMember, User)
            .join(User, User.id == WorkspaceMember.user_id)
            .where(where_clause)
            .order_by(
                WorkspaceMember.is_owner.desc(),
                WorkspaceMember.created_at.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        rows = (await session.execute(stmt)).all()
        return [(row[0], row[1]) for row in rows], total

    async def get_member(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        target_user_id: uuid.UUID,
    ) -> tuple[WorkspaceMember, User] | None:
        """Fetch a single member record + User within `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(WorkspaceMember, User)
            .join(User, User.id == WorkspaceMember.user_id)
            .where(
                WorkspaceMember.workspace_id == checked.workspace_id,
                WorkspaceMember.user_id == target_user_id,
            )
        )
        row = (await session.execute(stmt)).one_or_none()
        return (row[0], row[1]) if row is not None else None

    async def get_member_for_update(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        target_user_id: uuid.UUID,
    ) -> WorkspaceMember | None:
        """Acquire a row lock on a target member within `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(WorkspaceMember)
            .where(
                WorkspaceMember.workspace_id == checked.workspace_id,
                WorkspaceMember.user_id == target_user_id,
            )
            .with_for_update()
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def lock_owners_for_update(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
    ) -> list[WorkspaceMember]:
        """Lock all owner rows of `scope.workspace_id` in deterministic order (`FOR UPDATE`)."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(WorkspaceMember)
            .where(
                WorkspaceMember.workspace_id == checked.workspace_id,
                WorkspaceMember.is_owner.is_(True),
            )
            .order_by(WorkspaceMember.id.asc())
            .with_for_update()
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_membership_by_user(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> WorkspaceMember | None:
        """Check membership for `user_id` inside `workspace_id` (used when claiming invites)."""
        stmt = select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def add_invite(self, session: AsyncSession, invite: WorkspaceInvite) -> WorkspaceInvite:
        """Stage a new WorkspaceInvite record into the current transaction without committing."""
        session.add(invite)
        await session.flush()
        return invite

    async def list_invites(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        include_inactive: bool = False,
        now: datetime,
    ) -> list[WorkspaceInvite]:
        """List email/code invitations scoped strictly to `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        conditions = [WorkspaceInvite.workspace_id == checked.workspace_id]
        if not include_inactive:
            conditions.extend(
                [
                    WorkspaceInvite.revoked_at.is_(None),
                    WorkspaceInvite.expires_at > now,
                    WorkspaceInvite.use_count < WorkspaceInvite.max_uses,
                ]
            )
        stmt = (
            select(WorkspaceInvite)
            .where(and_(*conditions))
            .order_by(WorkspaceInvite.created_at.desc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_invite_by_id_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        invite_id: uuid.UUID,
    ) -> WorkspaceInvite | None:
        """Load a single invitation record strictly scoped to `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(WorkspaceInvite).where(
            WorkspaceInvite.id == invite_id,
            WorkspaceInvite.workspace_id == checked.workspace_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_invite_by_hash(
        self,
        session: AsyncSession,
        *,
        token_or_code_hash: str,
    ) -> WorkspaceInvite | None:
        """Look up invite by hashed token/code alongside active non-archived workspace."""
        stmt = (
            select(WorkspaceInvite)
            .join(Workspace, Workspace.id == WorkspaceInvite.workspace_id)
            .where(
                WorkspaceInvite.token_or_code_hash == token_or_code_hash,
                Workspace.archived_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def atomic_claim_invite(
        self,
        session: AsyncSession,
        *,
        token_or_code_hash: str,
        actor_email: str,
        now: datetime,
    ) -> WorkspaceInvite | None:
        """Atomically increment `use_count` only when valid, unrevoked, unexpired, & unexhausted."""
        active_ws_ids = select(Workspace.id).where(Workspace.archived_at.is_(None))
        stmt = (
            update(WorkspaceInvite)
            .where(
                WorkspaceInvite.token_or_code_hash == token_or_code_hash,
                WorkspaceInvite.revoked_at.is_(None),
                WorkspaceInvite.expires_at > now,
                WorkspaceInvite.use_count < WorkspaceInvite.max_uses,
                WorkspaceInvite.workspace_id.in_(active_ws_ids),
                or_(
                    WorkspaceInvite.invite_type != "email",
                    func.lower(func.coalesce(WorkspaceInvite.target_email, ""))
                    == actor_email.strip().lower(),
                ),
            )
            .values(use_count=WorkspaceInvite.use_count + 1)
            .returning(WorkspaceInvite)
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def revoke_active_codes(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        revoked_at: datetime,
    ) -> int:
        """Revoke all currently active shareable codes inside `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            update(WorkspaceInvite)
            .where(
                WorkspaceInvite.workspace_id == checked.workspace_id,
                WorkspaceInvite.invite_type == "code",
                WorkspaceInvite.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at)
        )
        res = await session.execute(stmt)
        return int(getattr(res, "rowcount", 0) or 0)
