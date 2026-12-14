"""Analysis, AnalysisSignal & RevisionSuggestion repository (4-layer SQL boundary)."""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import asc, delete, desc, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.analysis import Analysis, AnalysisSignal, RevisionSuggestion
from app.models.campaign import Campaign
from app.models.document import Document, DocumentVersion
from app.models.file import FileRecord
from app.models.workspace import Workspace, WorkspaceMember
from app.repositories.base import ScopedRepository
from app.schemas.analysis import AnalysisSortBy, AnalysisStatus, SortOrder
from app.schemas.file import FileCategory

_SORT_COLUMNS: dict[AnalysisSortBy, Any] = {
    "created_at": Analysis.created_at,
    "ai_probability": Analysis.ai_probability,
}


def _mime_to_category(mime: str) -> str:
    if mime.startswith("image/"):
        return "image"
    if mime == "application/pdf":
        return "pdf"
    return "docx"


class AnalysisRepository(ScopedRepository):
    """Scoped data-access methods for Analysis, Signals & RevisionSuggestions (never commits)."""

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
        return await self.get_accessible_analysis(
            session, analysis_id=analysis_id, scope=checked, for_update=for_update
        )

    async def get_by_id_scoped(
        self,
        session: AsyncSession,
        *,
        analysis_id: uuid.UUID,
        owner_id: uuid.UUID,
        for_update: bool = False,
    ) -> Analysis | None:
        """Fetch an analysis strictly owned by `owner_id` (legacy v1 & owner checks)."""
        stmt = select(Analysis).where(Analysis.id == analysis_id, Analysis.owner_id == owner_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_accessible_analysis(
        self,
        session: AsyncSession,
        *,
        analysis_id: uuid.UUID,
        scope: AccessScope,
        for_update: bool = False,
    ) -> Analysis | None:
        """Fetch an analysis accessible by owner, workspace reviewer, or global admin."""
        checked = self.require_scope(scope)
        stmt = select(Analysis).where(Analysis.id == analysis_id)
        if checked.system_role != "admin":
            reviewer_exists = exists().where(
                WorkspaceMember.workspace_id == Analysis.workspace_id,
                WorkspaceMember.user_id == checked.actor_id,
                WorkspaceMember.role == "reviewer",
                Workspace.id == WorkspaceMember.workspace_id,
                Workspace.archived_at.is_(None),
            )
            stmt = stmt.where(
                or_(
                    Analysis.owner_id == checked.actor_id,
                    (Analysis.workspace_id.is_not(None)) & reviewer_exists,
                )
            )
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

    async def find_active_for_version(
        self, session: AsyncSession, *, version_id: uuid.UUID
    ) -> Analysis | None:
        """Find active `queued` or `running` analysis for a DocumentVersion."""
        stmt = (
            select(Analysis)
            .where(
                Analysis.document_version_id == version_id,
                Analysis.status.in_(("queued", "running")),
            )
            .order_by(Analysis.run_no.desc())
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_latest_done_for_version(
        self, session: AsyncSession, *, version_id: uuid.UUID
    ) -> Analysis | None:
        """Return newest completed analysis run (`status = 'done'`) for a DocumentVersion."""
        stmt = (
            select(Analysis)
            .where(Analysis.document_version_id == version_id, Analysis.status == "done")
            .order_by(Analysis.run_no.desc(), Analysis.created_at.desc())
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def next_run_no_for_version(self, session: AsyncSession, *, version_id: uuid.UUID) -> int:
        """Return monotonic next `run_no` for a DocumentVersion."""
        stmt = select(func.coalesce(func.max(Analysis.run_no), 0)).where(
            Analysis.document_version_id == version_id
        )
        cur = int((await session.execute(stmt)).scalar_one())
        return cur + 1

    async def list_for_version_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
    ) -> list[Analysis]:
        """List all analysis runs for a DocumentVersion strictly filtered by scope."""
        checked = self.require_scope(scope)
        stmt = (
            select(Analysis)
            .join(DocumentVersion, DocumentVersion.id == Analysis.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                Document.id == document_id,
                DocumentVersion.id == version_id,
                Document.deleted_at.is_(None),
            )
        )
        if checked.system_role != "admin":
            reviewer_exists = exists().where(
                WorkspaceMember.workspace_id == Document.workspace_id,
                WorkspaceMember.user_id == checked.actor_id,
                WorkspaceMember.role == "reviewer",
                Workspace.id == WorkspaceMember.workspace_id,
                Workspace.archived_at.is_(None),
            )
            member_exists = exists().where(
                WorkspaceMember.workspace_id == Document.workspace_id,
                WorkspaceMember.user_id == checked.actor_id,
                Workspace.id == WorkspaceMember.workspace_id,
                Workspace.archived_at.is_(None),
            )
            stmt = stmt.where(
                member_exists,
                or_(Document.owner_id == checked.actor_id, reviewer_exists),
            )
        stmt = stmt.order_by(Analysis.run_no.desc(), Analysis.created_at.desc())
        return list((await session.execute(stmt)).scalars().all())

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
    ) -> tuple[list[tuple[Analysis, str, str, uuid.UUID | None, str | None]], int]:
        """List owner-scoped analyses across File v1 & DocumentVersion v2."""
        filters: list[Any] = [Analysis.owner_id == owner_id]
        if analysis_status is not None:
            filters.append(Analysis.status == analysis_status)
        if file_category is not None:
            if file_category == "image":
                filters.append(
                    or_(
                        FileRecord.file_category == "image",
                        DocumentVersion.media_kind == "image",
                    )
                )
            elif file_category == "pdf":
                filters.append(
                    or_(
                        FileRecord.file_category == "pdf",
                        DocumentVersion.mime_type == "application/pdf",
                    )
                )
            else:
                filters.append(
                    or_(
                        FileRecord.file_category == "docx",
                        (DocumentVersion.media_kind == "document")
                        & (DocumentVersion.mime_type != "application/pdf"),
                    )
                )

        count_stmt = (
            select(func.count(Analysis.id))
            .select_from(Analysis)
            .outerjoin(FileRecord, Analysis.file_id == FileRecord.id)
            .outerjoin(DocumentVersion, Analysis.document_version_id == DocumentVersion.id)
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
                DocumentVersion.mime_type,
                DocumentVersion.original_filename,
                DocumentVersion.document_id,
                FileRecord.ai_disclosure_level,
                DocumentVersion.ai_disclosure_level,
            )
            .outerjoin(FileRecord, Analysis.file_id == FileRecord.id)
            .outerjoin(DocumentVersion, Analysis.document_version_id == DocumentVersion.id)
            .where(*filters)
            .order_by(order_expr, Analysis.id.desc())
            .limit(limit)
            .offset(offset)
        )
        rows: list[tuple[Analysis, str, str, uuid.UUID | None, str | None]] = []
        for row in await session.execute(items_stmt):
            analysis_obj = row[0]
            if row[1] is not None and row[2] is not None:
                cat = str(row[1])
                fname = str(row[2])
            else:
                cat = _mime_to_category(str(row[3] or "application/pdf"))
                fname = str(row[4] or "submission")
            doc_id = row[5]
            raw_disc = row[7] if row[7] is not None else row[6]
            disc_level = str(raw_disc) if raw_disc is not None else None
            rows.append((analysis_obj, cat, fname, doc_id, disc_level))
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

    async def list_signals_for_analysis_checked(
        self, session: AsyncSession, *, analysis_id: uuid.UUID
    ) -> list[AnalysisSignal]:
        """List signals for an analysis already verified via `get_accessible_analysis`."""
        stmt = (
            select(AnalysisSignal)
            .where(AnalysisSignal.analysis_id == analysis_id)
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

    async def replace_revision_suggestions(
        self,
        session: AsyncSession,
        *,
        analysis_id: uuid.UUID,
        suggestions: Sequence[RevisionSuggestion],
    ) -> None:
        """Atomically replace revision advisories for one analysis (worker retry-idempotent)."""
        await session.execute(
            delete(RevisionSuggestion).where(RevisionSuggestion.analysis_id == analysis_id)
        )
        for item in suggestions:
            session.add(item)
        await session.flush()

    async def list_revision_suggestions(
        self, session: AsyncSession, *, analysis_id: uuid.UUID
    ) -> list[RevisionSuggestion]:
        """List ordered RevisionSuggestion rows for an already-authorized analysis."""
        stmt = (
            select(RevisionSuggestion)
            .where(RevisionSuggestion.analysis_id == analysis_id)
            .order_by(RevisionSuggestion.span_index.asc().nulls_last(), RevisionSuggestion.id.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_analysis_context_system(
        self, session: AsyncSession, *, analysis_id: uuid.UUID
    ) -> tuple[Analysis, Document | None, DocumentVersion | None, Campaign | None] | None:
        """Load Analysis with optional DocumentVersion/Document/Campaign for RBAC check."""
        stmt = (
            select(Analysis, Document, DocumentVersion, Campaign)
            .outerjoin(DocumentVersion, DocumentVersion.id == Analysis.document_version_id)
            .outerjoin(
                Document,
                (Document.id == DocumentVersion.document_id) & (Document.deleted_at.is_(None)),
            )
            .outerjoin(Campaign, Campaign.id == Document.campaign_id)
            .where(Analysis.id == analysis_id)
        )
        row = (await session.execute(stmt)).first()
        if row is None:
            return None
        return row[0], row[1], row[2], row[3]

    async def get_document_with_campaign_system(
        self, session: AsyncSession, *, document_id: uuid.UUID
    ) -> tuple[Document, Campaign | None] | None:
        """Load active Document + optional Campaign strictly for policy evaluation."""
        stmt = (
            select(Document, Campaign)
            .outerjoin(Campaign, Campaign.id == Document.campaign_id)
            .where(Document.id == document_id, Document.deleted_at.is_(None))
        )
        row = (await session.execute(stmt)).first()
        return (row[0], row[1]) if row is not None else None

    async def get_version_for_document_system(
        self, session: AsyncSession, *, document_id: uuid.UUID, version_id: uuid.UUID
    ) -> DocumentVersion | None:
        """Load specific DocumentVersion guaranteed to belong to active `document_id`."""
        stmt = (
            select(DocumentVersion)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                Document.id == document_id,
                Document.deleted_at.is_(None),
                DocumentVersion.id == version_id,
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_campaign_scoped(
        self, session: AsyncSession, *, scope: AccessScope, campaign_id: uuid.UUID
    ) -> Campaign | None:
        """Fetch Campaign strictly confined to `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.workspace_id == checked.workspace_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_campaign_rerunnable_docs_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        campaign_id: uuid.UUID,
        limit: int,
    ) -> list[tuple[Document, DocumentVersion | None]]:
        """List non-deleted documents & current versions inside campaign up to `limit`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(Document, DocumentVersion)
            .outerjoin(DocumentVersion, DocumentVersion.id == Document.current_version_id)
            .where(
                Document.workspace_id == checked.workspace_id,
                Document.campaign_id == campaign_id,
                Document.deleted_at.is_(None),
            )
            .order_by(Document.created_at.desc(), Document.id.desc())
            .limit(max(1, limit))
        )
        return [(row[0], row[1]) for row in (await session.execute(stmt)).all()]
