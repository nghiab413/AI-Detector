"""Layer 4: Scoped SQLAlchemy repository for `notifications` and user email prefs."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.campaign import Notification
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.repositories.base import ScopedRepository


class NotificationRepository(ScopedRepository):
    """Strict user-scoped SQL queries for notifications and digest scheduling."""

    async def count_unread_scoped(self, session: AsyncSession, *, scope: AccessScope) -> int:
        """Count unread notifications owned strictly by `scope.actor_id`."""
        checked = self.require_scope(scope)
        stmt = select(func.count(Notification.id)).where(
            Notification.user_id == checked.actor_id,
            Notification.read_at.is_(None),
        )
        return int((await session.execute(stmt)).scalar_one() or 0)

    async def list_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        unread_only: bool = False,
        workspace_id: uuid.UUID | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Notification], int, int]:
        """List notifications belonging strictly to `scope.actor_id`."""
        checked = self.require_scope(scope)
        filters = [Notification.user_id == checked.actor_id]
        if unread_only:
            filters.append(Notification.read_at.is_(None))
        if workspace_id is not None:
            filters.append(Notification.workspace_id == workspace_id)

        total = int(
            (
                await session.execute(select(func.count(Notification.id)).where(*filters))
            ).scalar_one()
            or 0
        )
        unread_count = await self.count_unread_scoped(session, scope=scope)
        rows = list(
            (
                await session.execute(
                    select(Notification)
                    .where(*filters)
                    .order_by(Notification.created_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return rows, total, unread_count

    async def get_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        notification_id: uuid.UUID,
        for_update: bool = False,
    ) -> Notification | None:
        """Fetch one notification owned by `scope.actor_id` (returns None on IDOR)."""
        checked = self.require_scope(scope)
        stmt = select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == checked.actor_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def mark_all_read_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        read_at: datetime,
        workspace_id: uuid.UUID | None = None,
    ) -> int:
        """Mark all caller's unread notifications as read safely."""
        checked = self.require_scope(scope)
        filters = [
            Notification.user_id == checked.actor_id,
            Notification.read_at.is_(None),
        ]
        if workspace_id is not None:
            filters.append(Notification.workspace_id == workspace_id)
        stmt = (
            update(Notification).where(*filters).values(read_at=read_at).returning(Notification.id)
        )
        updated = (await session.execute(stmt)).scalars().all()
        await session.flush()
        return len(updated)

    async def create_bulk_deduped_system(
        self, session: AsyncSession, *, rows: Sequence[dict[str, object]]
    ) -> list[Notification]:
        """Insert notifications across recipients using dedupe unique index cleanly."""
        if not rows:
            return []
        stmt = (
            pg_insert(Notification)
            .values(list(rows))
            .on_conflict_do_nothing(
                index_elements=["user_id", "dedupe_key"],
                index_where=Notification.dedupe_key.is_not(None),
            )
            .returning(Notification)
        )
        inserted = list((await session.execute(stmt)).scalars().all())
        await session.flush()
        return inserted

    async def get_user_scoped(self, session: AsyncSession, *, scope: AccessScope) -> User | None:
        """Load caller's active User row for notification preferences."""
        checked = self.require_scope(scope)
        stmt = select(User).where(
            User.id == checked.actor_id,
            User.is_active.is_(True),
            User.status == "active",
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_users_by_ids_system(
        self, session: AsyncSession, *, user_ids: Sequence[uuid.UUID]
    ) -> list[User]:
        """Load active users by IDs for system notifications or email dispatch."""
        if not user_ids:
            return []
        stmt = select(User).where(
            User.id.in_(list(user_ids)),
            User.is_active.is_(True),
            User.status == "active",
        )
        return list((await session.execute(stmt)).scalars().all())

    async def list_workspace_reviewer_ids_system(
        self, session: AsyncSession, *, workspace_id: uuid.UUID
    ) -> list[uuid.UUID]:
        """Return active reviewer user IDs in a workspace."""
        stmt = (
            select(User.id)
            .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
            .where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.role == "reviewer",
                User.is_active.is_(True),
                User.status == "active",
            )
        )
        return list((await session.execute(stmt)).scalars().all())

    async def list_digest_candidates_system(
        self, session: AsyncSession, *, limit: int = 200
    ) -> list[tuple[User, list[Notification]]]:
        """Group unread & undigested notifications by active users with `daily_digest`."""
        stmt = (
            select(Notification)
            .join(User, User.id == Notification.user_id)
            .where(
                Notification.read_at.is_(None),
                Notification.digested_at.is_(None),
                User.is_active.is_(True),
                User.status == "active",
                User.email_verified_at.is_not(None),
            )
            .order_by(Notification.created_at.asc())
            .limit(limit)
        )
        notifs = list((await session.execute(stmt)).scalars().all())
        if not notifs:
            return []
        uid_set = {n.user_id for n in notifs}
        users = await self.list_users_by_ids_system(session, user_ids=list(uid_set))
        user_map = {u.id: u for u in users}
        grouped: dict[uuid.UUID, list[Notification]] = {}
        for item in notifs:
            if item.user_id in user_map:
                grouped.setdefault(item.user_id, []).append(item)
        return [(user_map[uid], items) for uid, items in grouped.items()]

    async def mark_digested_system(
        self,
        session: AsyncSession,
        *,
        notification_ids: Sequence[uuid.UUID],
        digested_at: datetime,
    ) -> None:
        """Set `digested_at` so repeated digest runs never re-send identical alerts."""
        if not notification_ids:
            return
        stmt = (
            update(Notification)
            .where(Notification.id.in_(list(notification_ids)))
            .values(digested_at=digested_at)
        )
        await session.execute(stmt)
        await session.flush()
