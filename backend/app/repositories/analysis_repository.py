"""Analysis & AnalysisSignal repository — sole SQLAlchemy query boundary for analyses."""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import asc, delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.analysis import Analysis, AnalysisSignal
from app.models.file import FileRecord
from app.repositories.base import ScopedRepository
from app.schemas.analysis import AnalysisSortBy, AnalysisStatus, SortOrder
from app.schemas.file import FileCategory

_SORT_COLUMNS: dict[AnalysisSortBy, Any] = {  # SQLAlchemy ColumnElement union
    "created_at": Analysis.created_at,
    "ai_probability": Analysis.ai_probability,
}


class AnalysisRepository(ScopedRepository):
    """Owner-scoped data-access methods for Analysis & AnalysisSignal (never commits)."""

    async def get_by_id_for_scope(
        self,
        session: AsyncSession,
        *,
        analysis_id: uuid.UUID,
        scope: AccessScope | None,
        for_update: bool = False,
    ) -> Analysis | None:
        """Fetch an analysis strictly constrained to mandatory `AccessScope`."""
        checked = self.require_scope(scope)
        return await self.get_by_id_scoped(
            session, analysis_id=analysis_id, owner_id=checked.actor_id, for_update=for_update
        )

    async def get_by_id_scoped(
        self,
        session: AsyncSession,
        *,
        analysis_id: uuid.UUID,
        owner_id: uuid.UUID,
        for_update: bool = False,
    ) -> Analysis | None:
        """Fetch an analysis strictly owned by `owner_id`."""
        stmt = select(Analysis).where(Analysis.id == analysis_id, Analysis.owner_id == owner_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_id_worker(
        self, session: AsyncSession, *, analysis_id: uuid.UUID
    ) -> Analysis | None:
        """Worker-only lookup by primary key."""
        return await session.get(Analysis, analysis_id)

    async def find_active_for_file(
        self,
        session: AsyncSession,
        *,
        owner_id: uuid.UUID,
        file_id: uuid.UUID,
        algorithm_version: str,
    ) -> Analysis | None:
        """Find an existing queued/running/done analysis for idempotency."""
        stmt = select(Analysis).where(
            Analysis.owner_id == owner_id,
            Analysis.file_id == file_id,
            Analysis.algorithm_version == algorithm_version,
            Analysis.status.in_(("queued", "running", "done")),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def count_since(
        self, session: AsyncSession, *, owner_id: uuid.UUID, since: datetime
    ) -> int:
        """Count analyses created by `owner_id` since `since` for daily quota checks."""
        stmt = select(func.count(Analysis.id)).where(
            Analysis.owner_id == owner_id,
            Analysis.created_at >= since,
        )
        return int((await session.execute(stmt)).scalar_one())

    async def add(self, session: AsyncSession, analysis: Analysis) -> Analysis:
        """Insert a new Analysis record into the active transaction."""
        session.add(analysis)
        await session.flush()
        return analysis

    async def delete(self, session: AsyncSession, analysis: Analysis) -> None:
        """Delete an Analysis record within the active transaction."""
        await session.delete(analysis)
        await session.flush()

    async def list_for_file_scoped(
        self, session: AsyncSession, *, file_id: uuid.UUID, owner_id: uuid.UUID
    ) -> list[Analysis]:
        """List all analyses associated with an owned file."""
        stmt = select(Analysis).where(Analysis.file_id == file_id, Analysis.owner_id == owner_id)
        return list((await session.execute(stmt)).scalars().all())

    async def list_scoped(
        self,
        session: AsyncSession,
        *,
        owner_id: uuid.UUID,
        analysis_status: AnalysisStatus | None = None,
        file_category: FileCategory | None = None,
        sort_by: AnalysisSortBy = "created_at",
        sort_order: SortOrder = "desc",
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[tuple[Analysis, str, str, str | None]], int]:
        """List owner-scoped analyses joined with file category/filename/disclosure + total."""
        filters: list[Any] = [Analysis.owner_id == owner_id, FileRecord.owner_id == owner_id]
        if analysis_status is not None:
            filters.append(Analysis.status == analysis_status)
        if file_category is not None:
            filters.append(FileRecord.file_category == file_category)

        count_stmt = (
            select(func.count(Analysis.id))
            .select_from(Analysis)
            .join(FileRecord, Analysis.file_id == FileRecord.id)
            .where(*filters)
        )
        total = int((await session.execute(count_stmt)).scalar_one())

        sort_col = _SORT_COLUMNS[sort_by]
        order_expr = (
            asc(sort_col).nullslast() if sort_order == "asc" else desc(sort_col).nullslast()
        )
        items_stmt = (
            select(
                Analysis,
                FileRecord.file_category,
                FileRecord.original_filename,
                FileRecord.ai_disclosure_level,
            )
            .join(FileRecord, Analysis.file_id == FileRecord.id)
            .where(*filters)
            .order_by(order_expr, Analysis.id.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = [
            (row[0], str(row[1]), str(row[2]), str(row[3]) if row[3] is not None else None)
            for row in (await session.execute(items_stmt))
        ]
        return rows, total

    async def list_signals_scoped(
        self, session: AsyncSession, *, analysis_id: uuid.UUID, owner_id: uuid.UUID
    ) -> list[AnalysisSignal]:
        """List ordered signals for an owned analysis."""
        stmt = (
            select(AnalysisSignal)
            .where(
                AnalysisSignal.analysis_id == analysis_id,
                AnalysisSignal.owner_id == owner_id,
            )
            .order_by(AnalysisSignal.id.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def replace_signals(
        self,
        session: AsyncSession,
        *,
        analysis_id: uuid.UUID,
        signals: Sequence[AnalysisSignal],
    ) -> None:
        """Atomically replace all signal rows for an analysis (worker retry-idempotent)."""
        await session.execute(
            delete(AnalysisSignal).where(AnalysisSignal.analysis_id == analysis_id)
        )
        for sig in signals:
            session.add(sig)
        await session.flush()
