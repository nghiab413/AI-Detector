"""Workspace-scoped repository for Reference Library corpus items (Phase 10)."""

import uuid

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.similarity import DocumentFingerprint, ReferenceDocument
from app.repositories.base import ScopedRepository


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class ReferenceRepository(ScopedRepository):
    """Tenant-scoped SQLAlchemy repository for workspace Reference Library documents."""

    async def count_active(self, session: AsyncSession, *, scope: AccessScope) -> int:
        """Count active (non-deleted) reference documents inside `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(func.count(ReferenceDocument.id)).where(
            ReferenceDocument.workspace_id == checked.workspace_id,
            ReferenceDocument.deleted_at.is_(None),
        )
        return int((await session.execute(stmt)).scalar_one() or 0)

    async def create(
        self, session: AsyncSession, *, scope: AccessScope, ref: ReferenceDocument
    ) -> ReferenceDocument:
        """Persist a staged reference document inside `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        if ref.workspace_id != checked.workspace_id:
            raise ValueError("ReferenceDocument workspace_id mismatch with AccessScope.")
        session.add(ref)
        await session.flush()
        return ref

    async def get_active(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        reference_id: uuid.UUID,
        for_update: bool = False,
    ) -> ReferenceDocument | None:
        """Fetch an active reference document scoped to `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(ReferenceDocument).where(
            ReferenceDocument.id == reference_id,
            ReferenceDocument.workspace_id == checked.workspace_id,
            ReferenceDocument.deleted_at.is_(None),
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_active(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        search_query: str | None = None,
        status_filter: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ReferenceDocument], int]:
        """List active references in `scope.workspace_id` with optional pg_trgm search."""
        checked = self.require_scope(scope, require_workspace=True)
        conds = [
            ReferenceDocument.workspace_id == checked.workspace_id,
            ReferenceDocument.deleted_at.is_(None),
        ]
        if status_filter:
            conds.append(ReferenceDocument.status == status_filter)
        if search_query and search_query.strip():
            q = search_query.strip()
            escaped = f"%{_escape_like(q)}%"
            conds.append(
                or_(
                    ReferenceDocument.title.ilike(escaped, escape="\\"),
                    ReferenceDocument.source_label.ilike(escaped, escape="\\"),
                    ReferenceDocument.original_filename.ilike(escaped, escape="\\"),
                    func.similarity(ReferenceDocument.title, q) > 0.15,
                )
            )
        count_stmt = select(func.count(ReferenceDocument.id)).where(*conds)
        total = int((await session.execute(count_stmt)).scalar_one() or 0)
        stmt = (
            select(ReferenceDocument)
            .where(*conds)
            .order_by(ReferenceDocument.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list((await session.execute(stmt)).scalars().all())
        return items, total

    async def delete_permanent_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        ref: ReferenceDocument,
    ) -> list[str]:
        """Remove reference fingerprints and row inside `scope.workspace_id`; return S3 keys."""
        checked = self.require_scope(scope, require_workspace=True)
        if ref.workspace_id != checked.workspace_id:
            return []
        await session.execute(
            delete(DocumentFingerprint).where(
                DocumentFingerprint.source_type == "reference",
                DocumentFingerprint.source_id == ref.id,
            )
        )
        keys = [k for k in (ref.object_key, ref.extracted_text_key) if k]
        await session.delete(ref)
        await session.flush()
        return keys

    async def get_for_worker_system(
        self, session: AsyncSession, *, reference_id: uuid.UUID
    ) -> ReferenceDocument | None:
        """Worker/system lookup of a reference document by ID."""
        stmt = select(ReferenceDocument).where(
            ReferenceDocument.id == reference_id,
            ReferenceDocument.deleted_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()
