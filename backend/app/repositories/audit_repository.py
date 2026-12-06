"""AuditLog repository — append-only SQLAlchemy persistence for `audit_logs`."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog


class AuditRepository:
    """Append-only data-access helper for `audit_logs` (never updates, deletes, or commits)."""

    async def add(self, session: AsyncSession, entry: AuditLog) -> AuditLog:
        """Insert an audit log record into the active transaction."""
        session.add(entry)
        await session.flush()
        return entry
