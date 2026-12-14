"""Layer 4: Scoped SQLAlchemy repository for background jobs (`jobs`)."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.job import Job
from app.models.workspace import WorkspaceMember
from app.repositories.base import ScopedRepository


class JobRepository(ScopedRepository):
    """Persist, query, and manage background `jobs` strictly within caller visibility."""

    async def add(self, session: AsyncSession, job: Job) -> Job:
        """Stage a new Job row in the active transaction."""
        session.add(job)
        await session.flush()
        await session.refresh(job)
        return job

    async def get_active_by_idempotency(
        self, session: AsyncSession, *, idempotency_key: str
    ) -> Job | None:
        """Return currently active (`queued` or `running`) job matching idempotency key."""
        stmt = select(Job).where(
            Job.idempotency_key == idempotency_key,
            Job.status.in_(("queued", "running")),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_reviewer_workspace_ids(
        self, session: AsyncSession, *, user_id: uuid.UUID
    ) -> list[uuid.UUID]:
        """Return workspace IDs where `user_id` holds reviewer/owner visibility."""
        stmt = select(WorkspaceMember.workspace_id).where(
            WorkspaceMember.user_id == user_id,
            WorkspaceMember.role == "reviewer",
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_visible_job(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        job_id: uuid.UUID,
        reviewer_workspace_ids: Sequence[uuid.UUID],
        for_update: bool = False,
    ) -> Job | None:
        """Fetch job when created by caller or residing in caller's reviewer workspace."""
        checked = self.require_scope(scope)
        stmt = select(Job).where(Job.id == job_id)
        if checked.system_role != "admin":
            visibility = [Job.created_by == checked.actor_id]
            if reviewer_workspace_ids:
                visibility.append(Job.workspace_id.in_(list(reviewer_workspace_ids)))
            stmt = stmt.where(or_(*visibility))
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_visible_jobs(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        reviewer_workspace_ids: Sequence[uuid.UUID],
        ids: Sequence[uuid.UUID] | None = None,
        status_filter: str | None = None,
        workspace_id: uuid.UUID | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        """List jobs visible to caller with optional ID/status/workspace filters."""
        checked = self.require_scope(scope)
        filters = []
        if checked.system_role != "admin":
            visibility = [Job.created_by == checked.actor_id]
            if reviewer_workspace_ids:
                visibility.append(Job.workspace_id.in_(list(reviewer_workspace_ids)))
            filters.append(or_(*visibility))
        if ids:
            filters.append(Job.id.in_(list(ids)))
        if status_filter is not None:
            filters.append(Job.status == status_filter)
        if workspace_id is not None:
            filters.append(Job.workspace_id == workspace_id)

        count_stmt = select(func.count(Job.id)).where(*filters)
        total = int((await session.execute(count_stmt)).scalar_one() or 0)
        rows_stmt = (
            select(Job).where(*filters).order_by(Job.created_at.desc()).limit(limit).offset(offset)
        )
        rows = list((await session.execute(rows_stmt)).scalars().all())
        return rows, total

    async def get_by_id_system(
        self, session: AsyncSession, *, job_id: uuid.UUID, for_update: bool = False
    ) -> Job | None:
        """Worker/system-internal lookup by exact primary key."""
        stmt = select(Job).where(Job.id == job_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def find_latest_for_resource_system(
        self,
        session: AsyncSession,
        *,
        resource_type: str,
        resource_id: uuid.UUID,
        job_type: str,
    ) -> Job | None:
        """Worker helper to locate latest active/queued job for a resource."""
        stmt = (
            select(Job)
            .where(
                Job.resource_type == resource_type,
                Job.resource_id == resource_id,
                Job.job_type == job_type,
            )
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_stale_running_system(
        self, session: AsyncSession, *, stale_before: datetime, limit: int = 100
    ) -> list[Job]:
        """Find `running` jobs whose heartbeat timestamp passed `stale_before`."""
        stmt = (
            select(Job)
            .where(Job.status == "running", Job.updated_at < stale_before)
            .order_by(Job.updated_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list((await session.execute(stmt)).scalars().all())

    async def find_active_scan_job_for_version_system(
        self, session: AsyncSession, *, version_id: uuid.UUID
    ) -> Job | None:
        """Return latest active `scan` or `rescan` job for a DocumentVersion."""
        stmt = (
            select(Job)
            .where(
                Job.resource_type == "document_version",
                Job.resource_id == version_id,
                Job.job_type.in_(("scan", "rescan")),
                Job.status.in_(("queued", "running")),
            )
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()
