"""Garbage collection for stale pending uploads, TTL-expired files, and orphan objects."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.file_repository import FileRepository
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
    file_repo: FileRepository | None = None,
) -> CleanupReport:
    """Remove `pending` uploads older than cutoff along with any partial S3 object."""
    repo = file_repo or FileRepository()
    cutoff = (now or datetime.now(UTC)) - timedelta(minutes=older_than_minutes)
    stale_rows = await repo.list_expired_pending(session, cutoff=cutoff)
    deleted_s3 = 0
    for row in stale_rows:
        await storage.delete_object(row.object_key)
        deleted_s3 += 1
        await repo.delete(session, row)
    await session.commit()
    return CleanupReport(deleted_db_records=len(stale_rows), deleted_s3_objects=deleted_s3)


async def cleanup_expired_ttl_files(
    session: AsyncSession,
    storage: StorageService,
    *,
    now: datetime | None = None,
    file_repo: FileRepository | None = None,
) -> CleanupReport:
    """Remove files whose TTL `expires_at` has passed from RustFS and PostgreSQL."""
    repo = file_repo or FileRepository()
    current_time = now or datetime.now(UTC)
    expired_rows = await repo.list_expired_ttl(session, now=current_time)
    deleted_s3 = 0
    for row in expired_rows:
        await storage.delete_object(row.object_key)
        deleted_s3 += 1
        await repo.delete(session, row)
    await session.commit()
    return CleanupReport(deleted_db_records=len(expired_rows), deleted_s3_objects=deleted_s3)


async def cleanup_orphan_objects(
    session: AsyncSession,
    storage: StorageService,
    *,
    prefix: str = "users/",
    file_repo: FileRepository | None = None,
) -> int:
    """Delete RustFS objects under prefix that have no corresponding DB FileRecord."""
    repo = file_repo or FileRepository()
    known_keys = await repo.list_all_object_keys(session)
    all_keys = await storage.list_keys(prefix=prefix)
    removed = 0
    for key in all_keys:
        if "/derived/" in key:
            continue
        if key not in known_keys:
            await storage.delete_object(key)
            removed += 1
    return removed
