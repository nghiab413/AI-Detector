"""Garbage collection for stale pending uploads, TTL-expired files, and orphan objects."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.file import FileRecord
from app.services.storage import StorageService


@dataclass(frozen=True, slots=True)
class CleanupReport:
    """Counts of records and S3 objects removed during a cleanup run."""

    deleted_db_records: int
    deleted_s3_objects: int


async def cleanup_expired_pending_files(
    session: AsyncSession,
    storage: StorageService,
    *,
    older_than_minutes: int = 60,
    now: datetime | None = None,
) -> CleanupReport:
    """Remove `pending` uploads older than cutoff along with any partial S3 object."""
    cutoff = (now or datetime.now(UTC)) - timedelta(minutes=older_than_minutes)
    stmt = select(FileRecord).where(FileRecord.status == "pending", FileRecord.created_at < cutoff)
    stale_rows = (await session.execute(stmt)).scalars().all()
    deleted_s3 = 0
    for row in stale_rows:
        await storage.delete_object(row.object_key)
        deleted_s3 += 1
        await session.delete(row)
    await session.commit()
    return CleanupReport(deleted_db_records=len(stale_rows), deleted_s3_objects=deleted_s3)


async def cleanup_expired_ttl_files(
    session: AsyncSession,
    storage: StorageService,
    *,
    now: datetime | None = None,
) -> CleanupReport:
    """Remove files whose TTL `expires_at` has passed from RustFS and PostgreSQL."""
    current_time = now or datetime.now(UTC)
    stmt = select(FileRecord).where(FileRecord.expires_at <= current_time)
    expired_rows = (await session.execute(stmt)).scalars().all()
    deleted_s3 = 0
    for row in expired_rows:
        await storage.delete_object(row.object_key)
        deleted_s3 += 1
        await session.delete(row)
    await session.commit()
    return CleanupReport(deleted_db_records=len(expired_rows), deleted_s3_objects=deleted_s3)


async def cleanup_orphan_objects(
    session: AsyncSession,
    storage: StorageService,
    *,
    prefix: str = "users/",
) -> int:
    """Delete RustFS objects under prefix that have no corresponding DB FileRecord."""
    known_keys = set((await session.execute(select(FileRecord.object_key))).scalars().all())
    all_keys = await storage.list_keys(prefix=prefix)
    removed = 0
    for key in all_keys:
        if "/derived/" in key:
            continue
        if key not in known_keys:
            await storage.delete_object(key)
            removed += 1
    return removed
