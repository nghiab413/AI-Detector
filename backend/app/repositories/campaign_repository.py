"""Campaign & Calendar Repository — tenant-scoped DB access for campaigns and notifications."""

import uuid
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.campaign import Campaign, Notification
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.repositories.base import ScopedRepository


class CampaignRepository(ScopedRepository):
    """Scoped data-access layer for campaigns, calendar ranges, optimistic locks, and alerts."""

    async def add_campaign(self, session: AsyncSession, campaign: Campaign) -> Campaign:
        """Stage a new Campaign row in the current transaction without committing."""
        session.add(campaign)
        await session.flush()
        await session.refresh(campaign)
        return campaign

    async def refresh_campaign(self, session: AsyncSession, campaign: Campaign) -> None:
        """Flush pending changes and refresh DB-generated timestamps cleanly in async."""
        await session.flush()
        await session.refresh(campaign)

    async def get_campaign_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        campaign_id: uuid.UUID,
        allowed_statuses: tuple[str, ...] | None = None,
    ) -> Campaign | None:
        """Fetch a single Campaign strictly within `scope.workspace_id` and non-archived WS."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(Campaign)
            .join(Workspace, Workspace.id == Campaign.workspace_id)
            .where(
                Campaign.id == campaign_id,
                Campaign.workspace_id == checked.workspace_id,
                Workspace.archived_at.is_(None),
            )
        )
        if allowed_statuses is not None:
            stmt = stmt.where(Campaign.status.in_(allowed_statuses))
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_campaigns_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        allowed_statuses: tuple[str, ...],
        status_filter: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Campaign], int]:
        """List campaigns in `scope.workspace_id` honoring role visibility and pagination."""
        checked = self.require_scope(scope, require_workspace=True)
        filters = [
            Campaign.workspace_id == checked.workspace_id,
            Workspace.archived_at.is_(None),
            Campaign.status.in_(allowed_statuses),
        ]
        if status_filter is not None:
            filters.append(Campaign.status == status_filter)

        count_stmt = (
            select(func.count(Campaign.id))
            .select_from(Campaign)
            .join(Workspace, Workspace.id == Campaign.workspace_id)
            .where(*filters)
        )
        total = int((await session.execute(count_stmt)).scalar_one() or 0)

        rows_stmt = (
            select(Campaign)
            .join(Workspace, Workspace.id == Campaign.workspace_id)
            .where(*filters)
            .order_by(Campaign.deadline.asc(), Campaign.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list((await session.execute(rows_stmt)).scalars().all())
        return items, total

    async def list_calendar_campaigns(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        start_utc: datetime,
        end_utc: datetime,
        workspace_id_filter: uuid.UUID | None = None,
        allowed_statuses: tuple[str, ...] = ("open", "closed"),
    ) -> list[tuple[Campaign, Workspace, WorkspaceMember | None]]:
        """List campaigns overlapping [start_utc, end_utc] visible to `scope.actor_id`."""
        checked = self.require_scope(scope)
        is_admin = checked.system_role == "admin"

        if is_admin and workspace_id_filter is not None:
            stmt = (
                select(Campaign, Workspace, WorkspaceMember)
                .join(Workspace, Workspace.id == Campaign.workspace_id)
                .outerjoin(
                    WorkspaceMember,
                    (WorkspaceMember.workspace_id == Workspace.id)
                    & (WorkspaceMember.user_id == checked.actor_id),
                )
                .where(
                    Workspace.archived_at.is_(None),
                    Campaign.workspace_id == workspace_id_filter,
                    Campaign.start_at <= end_utc,
                    Campaign.end_at >= start_utc,
                )
            )
        else:
            stmt = (
                select(Campaign, Workspace, WorkspaceMember)
                .join(Workspace, Workspace.id == Campaign.workspace_id)
                .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
                .where(
                    WorkspaceMember.user_id == checked.actor_id,
                    Workspace.archived_at.is_(None),
                    Campaign.start_at <= end_utc,
                    Campaign.end_at >= start_utc,
                )
            )
            if workspace_id_filter is not None:
                stmt = stmt.where(Campaign.workspace_id == workspace_id_filter)
            if checked.system_role != "admin":
                # Enforce per-row workspace visibility:
                # guest -> open; author/member -> open/closed; reviewer -> all except filtered
                stmt = stmt.where(
                    (
                        (WorkspaceMember.role == "reviewer")
                        & Campaign.status.in_(("draft", "open", "closed", "archived"))
                    )
                    | ((WorkspaceMember.role == "guest") & (Campaign.status == "open"))
                    | (
                        WorkspaceMember.role.in_(("author", "member"))
                        & Campaign.status.in_(allowed_statuses)
                    )
                )

        stmt = stmt.order_by(Campaign.deadline.asc(), Campaign.start_at.asc())
        rows = (await session.execute(stmt)).all()
        return [(row[0], row[1], row[2]) for row in rows]

    async def atomic_update_schedule(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        campaign_id: uuid.UUID,
        expected_version: int,
        start_at: datetime,
        deadline: datetime,
        end_at: datetime,
    ) -> Campaign | None:
        """Atomically update schedule + increment version when expected_version matches."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            update(Campaign)
            .where(
                Campaign.id == campaign_id,
                Campaign.workspace_id == checked.workspace_id,
                Campaign.version == expected_version,
            )
            .values(
                start_at=start_at,
                deadline=deadline,
                end_at=end_at,
                version=Campaign.version + 1,
                updated_at=func.now(),
            )
            .returning(Campaign)
        )
        updated = (await session.execute(stmt)).scalar_one_or_none()
        if updated is not None:
            await session.flush()
            await session.refresh(updated)
        return updated

    async def get_workspace_by_scope(
        self, session: AsyncSession, *, scope: AccessScope
    ) -> Workspace | None:
        """Return active workspace matching `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Workspace).where(
            Workspace.id == checked.workspace_id,
            Workspace.archived_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_active_workspace_authors(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        exclude_user_id: uuid.UUID | None = None,
    ) -> list[User]:
        """List active workspace members with `role == 'author'` for schedule notifications."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(User)
            .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
            .where(
                WorkspaceMember.workspace_id == checked.workspace_id,
                WorkspaceMember.role == "author",
                User.is_active.is_(True),
                User.status == "active",
            )
        )
        if exclude_user_id is not None:
            stmt = stmt.where(User.id != exclude_user_id)
        return list((await session.execute(stmt)).scalars().all())

    async def insert_notifications_deduped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        rows: list[dict[str, object]],
    ) -> int:
        """Batch insert deduped notifications via partial unique index ON CONFLICT DO NOTHING."""
        checked = self.require_scope(scope, require_workspace=True)
        if not rows:
            return 0
        payload = [{**row, "workspace_id": checked.workspace_id} for row in rows]
        stmt = (
            pg_insert(Notification)
            .values(payload)
            .on_conflict_do_nothing(
                index_elements=["user_id", "dedupe_key"],
                index_where=Notification.dedupe_key.is_not(None),
            )
            .returning(Notification.id)
        )
        inserted = (await session.execute(stmt)).scalars().all()
        await session.flush()
        return len(inserted)
