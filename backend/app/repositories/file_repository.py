"""FileRecord repository — sole SQLAlchemy query boundary for `files`."""

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.file import FileRecord
from app.repositories.base import ScopedRepository
from app.schemas.file import FileCategory, FileStatus


class FileRepository(ScopedRepository):
    """Owner-scoped data-access methods for FileRecord (never commits transactions)."""

    async def get_by_id_for_scope(
        self,
        session: AsyncSession,
        *,
        file_id: uuid.UUID,
        scope: AccessScope | None,
        for_update: bool = False,
    ) -> FileRecord | None:
        """Fetch a file strictly constrained to mandatory `AccessScope`."""
        checked = self.require_scope(scope)
        return await self.get_by_id_scoped(
            session, file_id=file_id, owner_id=checked.actor_id, for_update=for_update
        )

    async def get_by_id_scoped(
        self,
        session: AsyncSession,
        *,
        file_id: uuid.UUID,
        owner_id: uuid.UUID,
        for_update: bool = False,
    ) -> FileRecord | None:
        """Fetch a single file strictly constrained to `owner_id`."""
        stmt = select(FileRecord).where(FileRecord.id == file_id, FileRecord.owner_id == owner_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_id_worker(
        self, session: AsyncSession, *, file_id: uuid.UUID
    ) -> FileRecord | None:
        """Worker-only lookup by primary key (never expose directly to HTTP routes)."""
        return await session.get(FileRecord, file_id)

    async def get_usage_stats(
        self, session: AsyncSession, *, owner_id: uuid.UUID
    ) -> tuple[int, int]:
        """Return `(non_rejected_count, total_bytes)` strictly for `owner_id`."""
        size_expr = func.coalesce(FileRecord.actual_size, FileRecord.declared_size)
        stmt = select(
            func.count(FileRecord.id),
            func.coalesce(func.sum(size_expr), 0),
        ).where(FileRecord.owner_id == owner_id, FileRecord.status != "rejected")
        row = (await session.execute(stmt)).one()
        return int(row[0]), int(row[1])

    async def add(self, session: AsyncSession, record: FileRecord) -> FileRecord:
        """Insert a new FileRecord into the active transaction."""
        session.add(record)
        await session.flush()
        return record

    async def delete(self, session: AsyncSession, record: FileRecord) -> None:
        """Delete a FileRecord within the active transaction."""
        await session.delete(record)
        await session.flush()

    async def list_scoped(
        self,
        session: AsyncSession,
        *,
        owner_id: uuid.UUID,
        file_status: FileStatus | None = None,
        file_category: FileCategory | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[FileRecord], int]:
        """List files owned strictly by `owner_id` along with total matching count."""
        filters = [FileRecord.owner_id == owner_id]
        if file_status is not None:
            filters.append(FileRecord.status == file_status)
        if file_category is not None:
            filters.append(FileRecord.file_category == file_category)

        total_stmt = select(func.count(FileRecord.id)).where(*filters)
        total = int((await session.execute(total_stmt)).scalar_one())

        items_stmt = (
            select(FileRecord)
            .where(*filters)
            .order_by(FileRecord.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = list((await session.execute(items_stmt)).scalars().all())
        return rows, total

    async def list_expired_pending(
        self, session: AsyncSession, *, cutoff: datetime
    ) -> list[FileRecord]:
        """Worker cleanup query: pending uploads created strictly before `cutoff`."""
        stmt = select(FileRecord).where(
            FileRecord.status == "pending", FileRecord.created_at < cutoff
        )
        return list((await session.execute(stmt)).scalars().all())

    async def list_expired_ttl(self, session: AsyncSession, *, now: datetime) -> list[FileRecord]:
        """Worker cleanup query: files whose `expires_at` has elapsed."""
        stmt = select(FileRecord).where(FileRecord.expires_at <= now)
        return list((await session.execute(stmt)).scalars().all())

    async def list_all_object_keys(self, session: AsyncSession) -> set[str]:
        """Worker orphan-GC query: return all known RustFS object keys."""
        return set((await session.execute(select(FileRecord.object_key))).scalars().all())
