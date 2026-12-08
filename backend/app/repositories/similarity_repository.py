"""Scope-enforced repository for similarity results, matches, & worker corpus indexing."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.document import Document, DocumentTag, DocumentVersion, Tag
from app.models.similarity import (
    DocumentFingerprint,
    ReferenceDocument,
    SimilarityMatch,
    SimilarityResult,
)
from app.models.user import User
from app.models.workspace import Workspace
from app.repositories.base import ScopedRepository
from app.similarity.winnowing import Fingerprint


@dataclass(frozen=True, slots=True)
class CandidateHit:
    """Aggregated fingerprint hit count identifying a candidate document or reference."""

    workspace_id: uuid.UUID
    source_type: str
    source_id: uuid.UUID
    document_id: uuid.UUID | None
    hit_count: int


@dataclass(frozen=True, slots=True)
class HydratedSubmissionCandidate:
    """Batch-loaded submission metadata needed for worker exact alignment and display."""

    version: DocumentVersion
    document: Document
    owner_name: str
    tags: set[str]


class SimilarityRepository(ScopedRepository):
    """Sole DB query layer for similarity results, matches & inverted fingerprints."""

    async def get_doc_and_version_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
    ) -> tuple[Document, DocumentVersion] | None:
        """Fetch active Document + DocumentVersion enforcing tenant & ownership scope."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(Document, DocumentVersion)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .where(
                Document.id == document_id,
                Document.workspace_id == checked.workspace_id,
                Document.deleted_at.is_(None),
                DocumentVersion.id == version_id,
            )
        )
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        row = (await session.execute(stmt)).first()
        return (row[0], row[1]) if row is not None else None

    async def get_latest_result_for_version_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        run_no: int | None = None,
    ) -> SimilarityResult | None:
        """Fetch latest (or explicit `run_no`) similarity run for a scoped version."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(SimilarityResult)
            .join(DocumentVersion, DocumentVersion.id == SimilarityResult.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                SimilarityResult.workspace_id == checked.workspace_id,
                SimilarityResult.document_version_id == version_id,
                Document.id == document_id,
                Document.deleted_at.is_(None),
            )
        )
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        if run_no is not None:
            stmt = stmt.where(SimilarityResult.run_no == run_no)
        else:
            stmt = stmt.order_by(SimilarityResult.run_no.desc()).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_results_for_version_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
    ) -> list[SimilarityResult]:
        """List all similarity runs for a scoped version ordered newest first."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(SimilarityResult)
            .join(DocumentVersion, DocumentVersion.id == SimilarityResult.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                SimilarityResult.workspace_id == checked.workspace_id,
                SimilarityResult.document_version_id == version_id,
                Document.id == document_id,
                Document.deleted_at.is_(None),
            )
            .order_by(SimilarityResult.run_no.desc())
        )
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        return list((await session.execute(stmt)).scalars().all())

    async def list_matches_for_result_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        similarity_result_id: uuid.UUID,
    ) -> list[SimilarityMatch]:
        """List matched sources belonging to a similarity result inside `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(SimilarityMatch)
            .join(SimilarityResult, SimilarityResult.id == SimilarityMatch.similarity_result_id)
            .where(
                SimilarityMatch.similarity_result_id == similarity_result_id,
                SimilarityResult.workspace_id == checked.workspace_id,
            )
            .order_by(SimilarityMatch.similarity_percent.desc(), SimilarityMatch.id.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_match_for_version_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        match_id: uuid.UUID,
    ) -> tuple[SimilarityResult, SimilarityMatch] | None:
        """Fetch a single SimilarityMatch scoped to workspace, document, & version."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(SimilarityResult, SimilarityMatch)
            .join(SimilarityMatch, SimilarityMatch.similarity_result_id == SimilarityResult.id)
            .join(DocumentVersion, DocumentVersion.id == SimilarityResult.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                SimilarityMatch.id == match_id,
                SimilarityResult.workspace_id == checked.workspace_id,
                SimilarityResult.document_version_id == version_id,
                Document.id == document_id,
                Document.deleted_at.is_(None),
            )
        )
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        row = (await session.execute(stmt)).first()
        return (row[0], row[1]) if row is not None else None

    async def count_other_versions_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        exclude_version_id: uuid.UUID,
    ) -> int:
        """Count validated sibling versions of the same submission (self-version context)."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(func.count(DocumentVersion.id))
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                Document.id == document_id,
                Document.workspace_id == checked.workspace_id,
                Document.deleted_at.is_(None),
                DocumentVersion.id != exclude_version_id,
                DocumentVersion.upload_status == "validated",
            )
        )
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        return int((await session.execute(stmt)).scalar_one() or 0)

    async def get_latest_scores_for_versions_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        version_ids: Sequence[uuid.UUID],
    ) -> dict[uuid.UUID, float]:
        """Return latest completed similarity_score per version_id inside scope."""
        checked = self.require_scope(scope, require_workspace=True)
        if not version_ids:
            return {}
        stmt = (
            select(SimilarityResult)
            .where(
                SimilarityResult.workspace_id == checked.workspace_id,
                SimilarityResult.document_version_id.in_(list(version_ids)),
                SimilarityResult.status == "completed",
                SimilarityResult.similarity_score.is_not(None),
            )
            .order_by(SimilarityResult.document_version_id, SimilarityResult.run_no.desc())
        )
        scores: dict[uuid.UUID, float] = {}
        for row in (await session.execute(stmt)).scalars().all():
            if row.document_version_id not in scores and row.similarity_score is not None:
                scores[row.document_version_id] = float(row.similarity_score)
        return scores

    async def find_active_for_version(
        self, session: AsyncSession, *, version_id: uuid.UUID
    ) -> SimilarityResult | None:
        """Return currently queued or running SimilarityResult for `version_id` if present."""
        stmt = (
            select(SimilarityResult)
            .where(
                SimilarityResult.document_version_id == version_id,
                SimilarityResult.status.in_(("queued", "running")),
            )
            .order_by(SimilarityResult.run_no.desc())
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def next_run_no_for_version(self, session: AsyncSession, *, version_id: uuid.UUID) -> int:
        """Return monotonically incremented run_no for a DocumentVersion."""
        stmt = select(func.coalesce(func.max(SimilarityResult.run_no), 0)).where(
            SimilarityResult.document_version_id == version_id
        )
        max_run = int((await session.execute(stmt)).scalar_one() or 0)
        return max_run + 1

    async def add_result(self, session: AsyncSession, result: SimilarityResult) -> SimilarityResult:
        """Stage a new SimilarityResult row and flush to obtain PK."""
        session.add(result)
        await session.flush()
        return result

    async def add_matches(self, session: AsyncSession, matches: Sequence[SimilarityMatch]) -> None:
        """Bulk stage matched source rows for a similarity check."""
        if not matches:
            return
        session.add_all(list(matches))
        await session.flush()

    async def replace_submission_fingerprints_system(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        fingerprints: Sequence[Fingerprint],
    ) -> int:
        """Worker/system incremental re-index of winnowing fingerprints for a submission."""
        await session.execute(
            delete(DocumentFingerprint).where(
                DocumentFingerprint.source_type == "submission",
                DocumentFingerprint.source_id == version_id,
            )
        )
        if not fingerprints:
            await session.flush()
            return 0
        rows = [
            {
                "workspace_id": workspace_id,
                "source_type": "submission",
                "source_id": version_id,
                "document_id": document_id,
                "hash_value": fp.hash_value,
                "token_offset": fp.token_offset,
                "char_start": fp.char_start,
                "char_end": fp.char_end,
            }
            for fp in fingerprints
        ]
        # Chunk inserts cleanly to respect Postgres 32,767 bind-parameter limit
        chunk_size = 2000
        for start in range(0, len(rows), chunk_size):
            await session.execute(insert(DocumentFingerprint), rows[start : start + chunk_size])
        await session.flush()
        return len(rows)

    async def replace_reference_fingerprints_system(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        reference_id: uuid.UUID,
        fingerprints: Sequence[Fingerprint],
    ) -> int:
        """Worker/system indexing of ReferenceDocument fingerprints."""
        await session.execute(
            delete(DocumentFingerprint).where(
                DocumentFingerprint.source_type == "reference",
                DocumentFingerprint.source_id == reference_id,
            )
        )
        if not fingerprints:
            await session.flush()
            return 0
        rows = [
            {
                "workspace_id": workspace_id,
                "source_type": "reference",
                "source_id": reference_id,
                "document_id": None,
                "hash_value": fp.hash_value,
                "token_offset": fp.token_offset,
                "char_start": fp.char_start,
                "char_end": fp.char_end,
            }
            for fp in fingerprints
        ]
        chunk_size = 2000
        for start in range(0, len(rows), chunk_size):
            await session.execute(insert(DocumentFingerprint), rows[start : start + chunk_size])
        await session.flush()
        return len(rows)

    async def delete_submission_fingerprints_by_document_system(
        self, session: AsyncSession, *, document_id: uuid.UUID
    ) -> None:
        """Remove all indexed fingerprints owned by a permanently purged Document."""
        await session.execute(
            delete(DocumentFingerprint).where(
                DocumentFingerprint.source_type == "submission",
                DocumentFingerprint.document_id == document_id,
            )
        )
        await session.flush()

    async def retrieve_fingerprint_candidates_system(
        self,
        session: AsyncSession,
        *,
        target_workspace_id: uuid.UUID,
        target_document_id: uuid.UUID,
        hash_values: Sequence[int],
        allow_cross_workspace: bool,
        limit: int = 20,
    ) -> list[CandidateHit]:
        """Worker/system inverted-index retrieval honoring self-version, trash & cross-ws opt-in."""
        if not hash_values:
            return []
        unique_hashes = list(dict.fromkeys(hash_values))[:20_000]
        raw_fetch_limit = max(limit * 4, 80)

        allowed_ws_ids: list[uuid.UUID] = [target_workspace_id]
        if allow_cross_workspace:
            ws_stmt = select(Workspace.id).where(
                Workspace.archived_at.is_(None),
                or_(
                    Workspace.id == target_workspace_id,
                    Workspace.allow_cross_workspace_matching.is_(True),
                ),
            )
            allowed_ws_ids = list((await session.execute(ws_stmt)).scalars().all())
            if not allowed_ws_ids:
                return []

        # Query 1: Aggregate strictly on the indexed (workspace_id, hash_value) B-tree first
        # so the planner never inverts into a full nested loop on fresh un-analyzed tables.
        sub_agg = (
            select(
                DocumentFingerprint.workspace_id,
                DocumentFingerprint.source_id,
                DocumentFingerprint.document_id,
                func.count().label("hit_count"),
            )
            .where(
                DocumentFingerprint.workspace_id.in_(allowed_ws_ids),
                DocumentFingerprint.source_type == "submission",
                DocumentFingerprint.hash_value.in_(unique_hashes),
                or_(
                    DocumentFingerprint.document_id.is_(None),
                    DocumentFingerprint.document_id != target_document_id,
                ),
            )
            .group_by(
                DocumentFingerprint.workspace_id,
                DocumentFingerprint.source_id,
                DocumentFingerprint.document_id,
            )
            .order_by(func.count().desc())
            .limit(raw_fetch_limit)
        )
        raw_sub_rows = (await session.execute(sub_agg)).all()

        hits: list[CandidateHit] = []
        if raw_sub_rows:
            candidate_vids = [src_id for _ws, src_id, _doc, _cnt in raw_sub_rows]
            valid_stmt = (
                select(DocumentVersion.id)
                .join(Document, Document.id == DocumentVersion.document_id)
                .where(
                    DocumentVersion.id.in_(candidate_vids),
                    DocumentVersion.upload_status == "validated",
                    Document.id != target_document_id,
                    Document.deleted_at.is_(None),
                )
            )
            valid_vids = set((await session.execute(valid_stmt)).scalars().all())
            for ws_id, src_id, doc_id, cnt in raw_sub_rows:
                if src_id in valid_vids:
                    hits.append(
                        CandidateHit(
                            workspace_id=ws_id,
                            source_type="submission",
                            source_id=src_id,
                            document_id=doc_id,
                            hit_count=int(cnt),
                        )
                    )

        ref_agg = (
            select(
                DocumentFingerprint.workspace_id,
                DocumentFingerprint.source_id,
                DocumentFingerprint.document_id,
                func.count().label("hit_count"),
            )
            .where(
                DocumentFingerprint.workspace_id == target_workspace_id,
                DocumentFingerprint.source_type == "reference",
                DocumentFingerprint.hash_value.in_(unique_hashes),
            )
            .group_by(
                DocumentFingerprint.workspace_id,
                DocumentFingerprint.source_id,
                DocumentFingerprint.document_id,
            )
            .order_by(func.count().desc())
            .limit(raw_fetch_limit)
        )
        raw_ref_rows = (await session.execute(ref_agg)).all()
        if raw_ref_rows:
            candidate_rids = [src_id for _ws, src_id, _doc, _cnt in raw_ref_rows]
            valid_ref_stmt = select(ReferenceDocument.id).where(
                ReferenceDocument.id.in_(candidate_rids),
                ReferenceDocument.workspace_id == target_workspace_id,
                ReferenceDocument.deleted_at.is_(None),
                ReferenceDocument.status == "indexed",
            )
            valid_rids = set((await session.execute(valid_ref_stmt)).scalars().all())
            for ws_id, src_id, doc_id, cnt in raw_ref_rows:
                if src_id in valid_rids:
                    hits.append(
                        CandidateHit(
                            workspace_id=ws_id,
                            source_type="reference",
                            source_id=src_id,
                            document_id=doc_id,
                            hit_count=int(cnt),
                        )
                    )

        hits.sort(key=lambda h: h.hit_count, reverse=True)
        return hits[:limit]

    async def retrieve_metadata_trgm_candidates_system(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        target_document_id: uuid.UUID,
        title_query: str,
        limit: int = 10,
    ) -> list[tuple[str, uuid.UUID]]:
        """Worker/system candidate lookup via title pg_trgm + same workspace active corpus."""
        clean_title = title_query.strip()
        stmt = (
            select(Document.current_version_id)
            .where(
                Document.workspace_id == workspace_id,
                Document.id != target_document_id,
                Document.deleted_at.is_(None),
                Document.current_version_id.is_not(None),
            )
            .order_by(
                func.similarity(Document.title, clean_title).desc()
                if clean_title
                else Document.updated_at.desc()
            )
            .limit(limit)
        )
        candidates: list[tuple[str, uuid.UUID]] = []
        for (vid,) in (await session.execute(stmt)).all():
            if vid is not None:
                candidates.append(("submission", vid))

        ref_stmt = (
            select(ReferenceDocument.id)
            .where(
                ReferenceDocument.workspace_id == workspace_id,
                ReferenceDocument.deleted_at.is_(None),
                ReferenceDocument.status == "indexed",
            )
            .order_by(
                func.similarity(ReferenceDocument.title, clean_title).desc()
                if clean_title
                else ReferenceDocument.created_at.desc()
            )
            .limit(limit)
        )
        for (rid,) in (await session.execute(ref_stmt)).all():
            candidates.append(("reference", rid))
        return candidates[:limit]

    async def load_submission_candidates_batch_system(
        self,
        session: AsyncSession,
        *,
        version_ids: Sequence[uuid.UUID],
    ) -> dict[uuid.UUID, HydratedSubmissionCandidate]:
        """Batch-load submission versions, parent docs, owners, and tag names."""
        if not version_ids:
            return {}
        stmt = (
            select(DocumentVersion, Document, User.display_name, User.email)
            .join(Document, Document.id == DocumentVersion.document_id)
            .join(User, User.id == Document.owner_id)
            .where(DocumentVersion.id.in_(list(version_ids)), Document.deleted_at.is_(None))
        )
        rows = (await session.execute(stmt)).all()
        doc_ids = list({doc.id for _ver, doc, _dn, _em in rows})
        tags_map: dict[uuid.UUID, set[str]] = {did: set() for did in doc_ids}
        if doc_ids:
            tag_stmt = (
                select(DocumentTag.document_id, Tag.name)
                .join(Tag, Tag.id == DocumentTag.tag_id)
                .where(DocumentTag.document_id.in_(doc_ids))
            )
            for did, tag_name in (await session.execute(tag_stmt)).all():
                tags_map.setdefault(did, set()).add(str(tag_name))

        out: dict[uuid.UUID, HydratedSubmissionCandidate] = {}
        for ver, doc, display_name, email in rows:
            owner_label = str(display_name).strip() if display_name else str(email)
            out[ver.id] = HydratedSubmissionCandidate(
                version=ver,
                document=doc,
                owner_name=owner_label,
                tags=tags_map.get(doc.id, set()),
            )
        return out

    async def list_document_tag_names_system(
        self, session: AsyncSession, *, document_id: uuid.UUID
    ) -> set[str]:
        """Worker/system helper returning assigned tag names for a single Document."""
        stmt = (
            select(Tag.name)
            .join(DocumentTag, DocumentTag.tag_id == Tag.id)
            .where(DocumentTag.document_id == document_id)
        )
        return {str(name) for (name,) in (await session.execute(stmt)).all()}

    async def load_references_batch_system(
        self,
        session: AsyncSession,
        *,
        reference_ids: Sequence[uuid.UUID],
    ) -> dict[uuid.UUID, ReferenceDocument]:
        """Batch-load indexed ReferenceDocuments by ID."""
        if not reference_ids:
            return {}
        stmt = select(ReferenceDocument).where(
            ReferenceDocument.id.in_(list(reference_ids)),
            ReferenceDocument.deleted_at.is_(None),
            ReferenceDocument.status == "indexed",
        )
        return {r.id: r for r in (await session.execute(stmt)).scalars().all()}

    async def list_image_candidates_system(
        self,
        session: AsyncSession,
        *,
        target_workspace_id: uuid.UUID,
        target_document_id: uuid.UUID,
        allow_cross_workspace: bool,
        limit: int = 400,
    ) -> tuple[list[tuple[DocumentVersion, Document, str]], list[ReferenceDocument]]:
        """Worker/system candidate lookup for image & embedded-image perceptual/SHA matching."""
        sub_stmt = (
            select(DocumentVersion, Document, User.display_name, User.email)
            .join(Document, Document.id == DocumentVersion.document_id)
            .join(User, User.id == Document.owner_id)
            .join(Workspace, Workspace.id == Document.workspace_id)
            .where(
                Document.id != target_document_id,
                Document.deleted_at.is_(None),
                Workspace.archived_at.is_(None),
                DocumentVersion.upload_status == "validated",
                or_(
                    DocumentVersion.media_kind == "image",
                    func.jsonb_array_length(DocumentVersion.embedded_image_hashes_json) > 0,
                ),
                (
                    or_(
                        Document.workspace_id == target_workspace_id,
                        Workspace.allow_cross_workspace_matching.is_(True),
                    )
                    if allow_cross_workspace
                    else Document.workspace_id == target_workspace_id
                ),
            )
            .order_by(DocumentVersion.created_at.desc())
            .limit(limit)
        )
        submissions: list[tuple[DocumentVersion, Document, str]] = []
        for ver, doc, display_name, email in (await session.execute(sub_stmt)).all():
            owner_label = str(display_name).strip() if display_name else str(email)
            submissions.append((ver, doc, owner_label))

        ref_stmt = (
            select(ReferenceDocument)
            .where(
                ReferenceDocument.workspace_id == target_workspace_id,
                ReferenceDocument.deleted_at.is_(None),
                ReferenceDocument.status == "indexed",
                or_(
                    ReferenceDocument.media_kind == "image",
                    func.jsonb_array_length(ReferenceDocument.embedded_image_hashes_json) > 0,
                ),
            )
            .order_by(ReferenceDocument.created_at.desc())
            .limit(limit)
        )
        references = list((await session.execute(ref_stmt)).scalars().all())
        return submissions, references

    async def mark_stale_failed_system(
        self,
        session: AsyncSession,
        *,
        similarity_id: uuid.UUID,
        error_code: str,
    ) -> None:
        """Mark an active similarity run failed inside a worker error handler."""
        await session.execute(
            update(SimilarityResult)
            .where(SimilarityResult.id == similarity_id)
            .values(status="failed", error_code=error_code)
        )
        await session.flush()

    async def get_latest_completed_for_version_system(
        self, session: AsyncSession, *, version_id: uuid.UUID
    ) -> SimilarityResult | None:
        """Worker/chat system lookup returning latest completed similarity summary if present."""
        stmt = (
            select(SimilarityResult)
            .where(
                SimilarityResult.document_version_id == version_id,
                SimilarityResult.status == "completed",
                SimilarityResult.similarity_score.is_not(None),
            )
            .order_by(SimilarityResult.run_no.desc())
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_document_and_version_system(
        self,
        session: AsyncSession,
        *,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
    ) -> tuple[Document, DocumentVersion] | None:
        """Internal RBAC bootstrap lookup returning Document + Version for `authorize()`."""
        stmt = (
            select(Document, DocumentVersion)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .where(
                Document.id == document_id,
                Document.deleted_at.is_(None),
                DocumentVersion.id == version_id,
            )
        )
        row = (await session.execute(stmt)).first()
        return (row[0], row[1]) if row is not None else None
