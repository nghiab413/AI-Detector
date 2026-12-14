"""AuditLog repository — append-only SQLAlchemy persistence & scoped queries for `audit_logs`."""

import uuid
from datetime import datetime

from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog

_AUDIT_CHAIN_LOCK_KEY = 4_913_013_001


class AuditRepository:
    """Append-only data-access helper for `audit_logs` (never updates, deletes, or commits)."""

    async def acquire_chain_lock_and_latest_hash(self, session: AsyncSession) -> str | None:
        """Serialize hash-chain tip lookup within the current transaction and return latest hash."""
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:lock_key)"),
            {"lock_key": _AUDIT_CHAIN_LOCK_KEY},
        )
        stmt = (
            select(AuditLog.entry_hash)
            .where(AuditLog.entry_hash.is_not(None))
            .order_by(desc(AuditLog.created_at), desc(AuditLog.id))
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def add(self, session: AsyncSession, entry: AuditLog) -> AuditLog:
        """Insert an audit log record into the active transaction."""
        session.add(entry)
        await session.flush()
        return entry

    async def search_audit_logs(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
        event_type: str | None = None,
        resource_type: str | None = None,
        outcome: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditLog], int]:
        """Filter and paginate immutable audit log entries (workspace-scoped when given)."""
        filters = []
        if workspace_id is not None:
            filters.append(AuditLog.workspace_id == workspace_id)
        if actor_user_id is not None:
            filters.append(AuditLog.actor_user_id == actor_user_id)
        if event_type:
            filters.append(AuditLog.event_type.ilike(f"%{event_type.strip()}%"))
        if resource_type:
            filters.append(AuditLog.resource_type == resource_type.strip())
        if outcome:
            filters.append(AuditLog.outcome == outcome.strip())
        if date_from is not None:
            filters.append(AuditLog.created_at >= date_from)
        if date_to is not None:
            filters.append(AuditLog.created_at <= date_to)

        count_stmt = select(func.count(AuditLog.id)).where(*filters)
        total = int((await session.execute(count_stmt)).scalar_one() or 0)

        rows_stmt = (
            select(AuditLog)
            .where(*filters)
            .order_by(desc(AuditLog.created_at), desc(AuditLog.id))
            .limit(limit)
            .offset(offset)
        )
        rows = list((await session.execute(rows_stmt)).scalars().all())
        return rows, total

    async def list_chained_entries_asc(
        self, session: AsyncSession, *, limit: int = 2000
    ) -> list[AuditLog]:
        """Load hash-chained audit entries in chronological order for integrity verification."""
        stmt = (
            select(AuditLog)
            .where(AuditLog.entry_hash.is_not(None))
            .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())
