"""Layer 4: Scoped SQLAlchemy repository for Phase 11 Reviews, Notes, Templates & Appeals."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Select, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.policy import AccessScope
from app.models.analysis import Analysis
from app.models.campaign import Campaign
from app.models.document import Document, DocumentVersion
from app.models.review import (
    Appeal,
    AppealAttachment,
    Review,
    ReviewNote,
    ReviewNoteRevision,
    ReviewNoteTemplate,
)
from app.models.similarity import SimilarityResult
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.repositories.base import ScopedRepository
from app.schemas.review import ReviewQueueFilters

_REVIEWABLE_QUEUE_STATUSES: tuple[str, ...] = (
    "flagged",
    "appealed",
    "pending_review",
    "approved",
    "rejected",
)


@dataclass(frozen=True, slots=True)
class ReviewQueueRow:
    """Hydrated queue row returned by `ReviewRepository.list_review_queue`."""

    document: Document
    campaign_title: str | None
    owner_name: str | None
    assigned_reviewer_name: str | None
    locked_by_name: str | None
    media_kind: str | None
    ai_probability: float | None
    similarity_score: float | None
    open_appeal_id: uuid.UUID | None
    notes_count: int
    blind_grading: bool = False


def _latest_ai_subquery() -> Select[tuple[Decimal | None]]:
    return (
        select(Analysis.ai_probability)
        .where(
            Analysis.document_version_id == Document.current_version_id,
            Analysis.status == "done",
        )
        .order_by(Analysis.run_no.desc(), Analysis.created_at.desc())
        .limit(1)
    )


def _latest_similarity_subquery() -> Select[tuple[Decimal]]:
    return (
        select(
            func.coalesce(
                SimilarityResult.effective_similarity_score,
                SimilarityResult.similarity_score,
            )
        )
        .where(
            SimilarityResult.document_version_id == Document.current_version_id,
            SimilarityResult.status == "completed",
        )
        .order_by(SimilarityResult.run_no.desc(), SimilarityResult.created_at.desc())
        .limit(1)
    )


def _open_appeal_subquery() -> Select[tuple[uuid.UUID]]:
    return (
        select(Appeal.id)
        .where(Appeal.document_id == Document.id, Appeal.status == "open")
        .order_by(Appeal.created_at.desc())
        .limit(1)
    )


def _notes_count_subquery() -> Select[tuple[int]]:
    return select(func.count(ReviewNote.id)).where(
        ReviewNote.document_id == Document.id,
        ReviewNote.deleted_at.is_(None),
    )


class ReviewRepository(ScopedRepository):
    """Sole SQLAlchemy access point for reviews, positioned notes, templates, and appeals."""

    async def list_review_queue(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        filters: ReviewQueueFilters,
    ) -> tuple[list[ReviewQueueRow], dict[str, int], int]:
        """List workspace review queue rows, status counts, and filtered total without N+1."""
        checked = self.require_scope(scope, require_workspace=True)
        owner_u = aliased(User)
        assignee_u = aliased(User)
        locker_u = aliased(User)

        ai_col = _latest_ai_subquery().scalar_subquery().label("ai_prob")
        sim_col = _latest_similarity_subquery().scalar_subquery().label("sim_score")
        open_appeal_col = _open_appeal_subquery().scalar_subquery().label("open_appeal_id")
        notes_col = _notes_count_subquery().scalar_subquery().label("notes_count")

        base_conditions = [
            Document.workspace_id == checked.workspace_id,
            Document.deleted_at.is_(None),
            Document.submission_status.in_(_REVIEWABLE_QUEUE_STATUSES),
        ]
        if filters.campaign_id is not None:
            base_conditions.append(Document.campaign_id == filters.campaign_id)
        if filters.unassigned_only:
            base_conditions.append(Document.assigned_reviewer_id.is_(None))
        elif filters.assigned_to is not None:
            base_conditions.append(Document.assigned_reviewer_id == filters.assigned_to)
        if filters.is_late is not None:
            base_conditions.append(Document.is_late == filters.is_late)
        if filters.search:
            pattern = f"%{filters.search.strip()}%"
            base_conditions.append(
                or_(
                    Document.title.ilike(pattern),
                    owner_u.display_name.ilike(pattern),
                    owner_u.email.ilike(pattern),
                )
            )

        counts_stmt = (
            select(Document.submission_status, func.count(Document.id))
            .outerjoin(owner_u, owner_u.id == Document.owner_id)
            .where(*base_conditions)
            .group_by(Document.submission_status)
        )
        counts: dict[str, int] = {k: 0 for k in _REVIEWABLE_QUEUE_STATUSES}
        for row_status, cnt in (await session.execute(counts_stmt)).all():
            counts[str(row_status)] = int(cnt)

        filtered_conditions = list(base_conditions)
        if filters.status:
            filtered_conditions.append(Document.submission_status == filters.status)
        if filters.min_ai is not None:
            filtered_conditions.append(ai_col >= filters.min_ai)
        if filters.min_similarity is not None:
            filtered_conditions.append(sim_col >= filters.min_similarity)

        total_stmt = (
            select(func.count(Document.id))
            .outerjoin(owner_u, owner_u.id == Document.owner_id)
            .where(*filtered_conditions)
        )
        total = int((await session.execute(total_stmt)).scalar_one())

        priority_rank = case(
            (Document.submission_status == "appealed", literal(0)),
            (Document.submission_status == "flagged", literal(1)),
            (Document.submission_status == "pending_review", literal(2)),
            (Document.submission_status == "rejected", literal(3)),
            else_=literal(4),
        )
        order_clauses: list[object]
        if filters.sort == "ai_desc":
            order_clauses = [ai_col.desc().nullslast(), Document.created_at.desc()]
        elif filters.sort == "similarity_desc":
            order_clauses = [sim_col.desc().nullslast(), Document.created_at.desc()]
        elif filters.sort == "created_asc":
            order_clauses = [Document.created_at.asc()]
        elif filters.sort == "created_desc":
            order_clauses = [Document.created_at.desc()]
        else:
            order_clauses = [
                priority_rank.asc(),
                ai_col.desc().nullslast(),
                sim_col.desc().nullslast(),
                Document.created_at.asc(),
            ]

        rows_stmt = (
            select(
                Document,
                Campaign.title,
                func.coalesce(owner_u.display_name, owner_u.email),
                func.coalesce(assignee_u.display_name, assignee_u.email),
                func.coalesce(locker_u.display_name, locker_u.email),
                DocumentVersion.media_kind,
                ai_col,
                sim_col,
                open_appeal_col,
                notes_col,
                Campaign.blind_grading,
            )
            .outerjoin(Campaign, Campaign.id == Document.campaign_id)
            .outerjoin(owner_u, owner_u.id == Document.owner_id)
            .outerjoin(assignee_u, assignee_u.id == Document.assigned_reviewer_id)
            .outerjoin(locker_u, locker_u.id == Document.review_locked_by)
            .outerjoin(DocumentVersion, DocumentVersion.id == Document.current_version_id)
            .where(*filtered_conditions)
            .order_by(*order_clauses)  # type: ignore[arg-type]
            .limit(filters.limit)
            .offset(filters.offset)
        )
        raw_rows = (await session.execute(rows_stmt)).all()
        items = [
            ReviewQueueRow(
                document=row[0],
                campaign_title=str(row[1]) if row[1] is not None else None,
                owner_name=str(row[2]) if row[2] is not None else None,
                assigned_reviewer_name=str(row[3]) if row[3] is not None else None,
                locked_by_name=str(row[4]) if row[4] is not None else None,
                media_kind=str(row[5]) if row[5] is not None else None,
                ai_probability=float(row[6]) if row[6] is not None else None,
                similarity_score=float(row[7]) if row[7] is not None else None,
                open_appeal_id=row[8],
                notes_count=int(row[9] or 0),
                blind_grading=bool(row[10]) if row[10] is not None else False,
            )
            for row in raw_rows
        ]
        return items, counts, total

    async def get_document_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        for_update: bool = False,
    ) -> Document | None:
        """Fetch an active document enforcing workspace & `owner_only` isolation."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Document).where(
            Document.id == document_id,
            Document.workspace_id == checked.workspace_id,
            Document.deleted_at.is_(None),
        )
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_documents_by_ids_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_ids: Sequence[uuid.UUID],
        for_update: bool = False,
    ) -> list[Document]:
        """Fetch multiple active workspace documents ordered deterministically (deadlock-safe)."""
        checked = self.require_scope(scope, require_workspace=True)
        if not document_ids:
            return []
        stmt = (
            select(Document)
            .where(
                Document.workspace_id == checked.workspace_id,
                Document.id.in_(list(document_ids)),
                Document.deleted_at.is_(None),
            )
            .order_by(Document.id.asc())
        )
        if for_update:
            stmt = stmt.with_for_update()
        return list((await session.execute(stmt)).scalars().all())

    async def get_document_for_admin_override(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        for_update: bool = True,
    ) -> Document | None:
        """Load any active document strictly for verified system-admin override."""
        checked = self.require_scope(scope)
        if checked.system_role != "admin":
            return None
        stmt = select(Document).where(
            Document.id == document_id,
            Document.deleted_at.is_(None),
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_campaign_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        campaign_id: uuid.UUID,
    ) -> Campaign | None:
        """Load a campaign belonging to `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.workspace_id == checked.workspace_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_version_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
    ) -> DocumentVersion | None:
        """Load a document version strictly belonging to `(scope.workspace_id, document_id)`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(DocumentVersion)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                DocumentVersion.id == version_id,
                DocumentVersion.document_id == document_id,
                Document.workspace_id == checked.workspace_id,
                Document.deleted_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def is_workspace_reviewer(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        user_id: uuid.UUID,
    ) -> bool:
        """Check whether `user_id` is an active reviewer/owner in `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(WorkspaceMember.id).where(
            WorkspaceMember.workspace_id == checked.workspace_id,
            WorkspaceMember.user_id == user_id,
            WorkspaceMember.role == "reviewer",
        )
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    async def list_workspace_reviewer_ids(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
    ) -> list[uuid.UUID]:
        """Return user IDs of all reviewers/owners in `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(WorkspaceMember.user_id).where(
            WorkspaceMember.workspace_id == checked.workspace_id,
            WorkspaceMember.role == "reviewer",
        )
        return list((await session.execute(stmt)).scalars().all())

    async def load_user_names(
        self,
        session: AsyncSession,
        *,
        user_ids: Sequence[uuid.UUID],
    ) -> dict[uuid.UUID, str]:
        """Batch-load display names (falling back to email) for a set of user IDs."""
        unique_ids = list(dict.fromkeys(user_ids))
        if not unique_ids:
            return {}
        stmt = select(User.id, func.coalesce(User.display_name, User.email)).where(
            User.id.in_(unique_ids)
        )
        return {row[0]: str(row[1]) for row in (await session.execute(stmt)).all()}

    async def load_workspace_roles(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        user_ids: Sequence[uuid.UUID],
    ) -> dict[uuid.UUID, str]:
        """Batch-load workspace roles for authors of notes inside `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        unique_ids = list(dict.fromkeys(user_ids))
        if not unique_ids:
            return {}
        stmt = select(WorkspaceMember.user_id, WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == checked.workspace_id,
            WorkspaceMember.user_id.in_(unique_ids),
        )
        return {row[0]: str(row[1]) for row in (await session.execute(stmt)).all()}

    async def create_review(
        self,
        session: AsyncSession,
        *,
        review: Review,
    ) -> Review:
        """Stage a new immutable Review decision row (commit belongs to controller)."""
        session.add(review)
        await session.flush()
        await session.refresh(review)
        return review

    async def list_reviews_for_document(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> list[Review]:
        """List immutable review decisions for `document_id` scoped to workspace."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(Review)
            .where(
                Review.workspace_id == checked.workspace_id,
                Review.document_id == document_id,
            )
            .order_by(Review.created_at.desc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_latest_rejected_review(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> Review | None:
        """Return the most recent `rejected` review for `document_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(Review)
            .where(
                Review.workspace_id == checked.workspace_id,
                Review.document_id == document_id,
                Review.decision == "rejected",
            )
            .order_by(Review.created_at.desc())
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_notes_for_document(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        include_internal: bool,
        include_deleted: bool = False,
    ) -> tuple[list[ReviewNote], dict[uuid.UUID, list[ReviewNoteRevision]]]:
        """List document notes with mandatory DB-level isolation of `internal` visibility."""
        checked = self.require_scope(scope, require_workspace=True)
        conditions = [
            ReviewNote.workspace_id == checked.workspace_id,
            ReviewNote.document_id == document_id,
        ]
        if not include_internal:
            conditions.append(ReviewNote.visibility == "author_visible")
        if not include_deleted:
            conditions.append(ReviewNote.deleted_at.is_(None))

        notes_stmt = select(ReviewNote).where(*conditions).order_by(ReviewNote.created_at.asc())
        notes = list((await session.execute(notes_stmt)).scalars().all())
        if not notes:
            return [], {}

        note_ids = [n.id for n in notes]
        rev_stmt = (
            select(ReviewNoteRevision)
            .where(ReviewNoteRevision.note_id.in_(note_ids))
            .order_by(ReviewNoteRevision.created_at.desc())
        )
        revisions_map: dict[uuid.UUID, list[ReviewNoteRevision]] = {nid: [] for nid in note_ids}
        for rev in (await session.execute(rev_stmt)).scalars().all():
            revisions_map[rev.note_id].append(rev)
        return notes, revisions_map

    async def get_note_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        note_id: uuid.UUID,
        include_internal: bool,
        for_update: bool = False,
    ) -> ReviewNote | None:
        """Load a single review note respecting workspace, document-owner & visibility isolation."""
        checked = self.require_scope(scope, require_workspace=True)
        conditions = [
            ReviewNote.id == note_id,
            ReviewNote.workspace_id == checked.workspace_id,
            Document.deleted_at.is_(None),
        ]
        if checked.owner_only:
            conditions.append(Document.owner_id == checked.actor_id)
        if not include_internal:
            conditions.append(ReviewNote.visibility == "author_visible")
        stmt = (
            select(ReviewNote)
            .join(Document, Document.id == ReviewNote.document_id)
            .where(*conditions)
        )
        if for_update:
            stmt = stmt.with_for_update(of=ReviewNote)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def create_note(self, session: AsyncSession, *, note: ReviewNote) -> ReviewNote:
        """Stage a new ReviewNote row."""
        session.add(note)
        await session.flush()
        await session.refresh(note)
        return note

    async def create_note_revision(
        self,
        session: AsyncSession,
        *,
        revision: ReviewNoteRevision,
    ) -> ReviewNoteRevision:
        """Stage an immutable ReviewNoteRevision audit entry."""
        session.add(revision)
        await session.flush()
        await session.refresh(revision)
        return revision

    async def list_note_revisions(
        self,
        session: AsyncSession,
        *,
        note_id: uuid.UUID,
    ) -> list[ReviewNoteRevision]:
        """List revisions for a single note ordered newest first."""
        stmt = (
            select(ReviewNoteRevision)
            .where(ReviewNoteRevision.note_id == note_id)
            .order_by(ReviewNoteRevision.created_at.desc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def list_templates(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
    ) -> list[ReviewNoteTemplate]:
        """List custom workspace canned review templates."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(ReviewNoteTemplate)
            .where(ReviewNoteTemplate.workspace_id == checked.workspace_id)
            .order_by(ReviewNoteTemplate.created_at.desc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_template_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        template_id: uuid.UUID,
    ) -> ReviewNoteTemplate | None:
        """Load one canned template inside `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(ReviewNoteTemplate).where(
            ReviewNoteTemplate.id == template_id,
            ReviewNoteTemplate.workspace_id == checked.workspace_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def template_title_exists(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        title: str,
    ) -> bool:
        """Check case-insensitive duplicate template title inside workspace."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(ReviewNoteTemplate.id).where(
            ReviewNoteTemplate.workspace_id == checked.workspace_id,
            func.lower(ReviewNoteTemplate.title) == title.strip().lower(),
        )
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    async def create_template(
        self,
        session: AsyncSession,
        *,
        template: ReviewNoteTemplate,
    ) -> ReviewNoteTemplate:
        """Stage a new workspace canned template."""
        session.add(template)
        await session.flush()
        await session.refresh(template)
        return template

    async def delete_template(
        self,
        session: AsyncSession,
        *,
        template: ReviewNoteTemplate,
    ) -> None:
        """Delete a workspace canned template."""
        await session.delete(template)
        await session.flush()

    async def list_appeals_for_document(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> tuple[list[Appeal], dict[uuid.UUID, list[AppealAttachment]]]:
        """List all appeals for `document_id` with batch-loaded evidence attachments."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(Appeal)
            .where(
                Appeal.workspace_id == checked.workspace_id,
                Appeal.document_id == document_id,
            )
            .order_by(Appeal.created_at.desc())
        )
        appeals = list((await session.execute(stmt)).scalars().all())
        if not appeals:
            return [], {}
        appeal_ids = [a.id for a in appeals]
        att_stmt = (
            select(AppealAttachment)
            .where(AppealAttachment.appeal_id.in_(appeal_ids))
            .order_by(AppealAttachment.created_at.asc())
        )
        att_map: dict[uuid.UUID, list[AppealAttachment]] = {aid: [] for aid in appeal_ids}
        for att in (await session.execute(att_stmt)).scalars().all():
            att_map[att.appeal_id].append(att)
        return appeals, att_map

    async def get_appeal_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
        for_update: bool = False,
    ) -> Appeal | None:
        """Load an appeal enforcing workspace & `owner_only` isolation."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Appeal).where(
            Appeal.id == appeal_id,
            Appeal.workspace_id == checked.workspace_id,
        )
        if checked.owner_only:
            stmt = stmt.where(Appeal.author_id == checked.actor_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def count_appeals_for_review(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        review_id: uuid.UUID,
    ) -> int:
        """Count appeals already submitted against a specific rejected review."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(func.count(Appeal.id)).where(
            Appeal.workspace_id == checked.workspace_id,
            Appeal.review_id == review_id,
        )
        return int((await session.execute(stmt)).scalar_one())

    async def has_open_appeal(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> bool:
        """Return True if `document_id` currently has an open appeal."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Appeal.id).where(
            Appeal.workspace_id == checked.workspace_id,
            Appeal.document_id == document_id,
            Appeal.status == "open",
        )
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    async def create_appeal(self, session: AsyncSession, *, appeal: Appeal) -> Appeal:
        """Stage a new Appeal row."""
        session.add(appeal)
        await session.flush()
        await session.refresh(appeal)
        return appeal

    async def count_appeal_attachments(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
    ) -> int:
        """Count non-failed attachments currently linked to an appeal."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(func.count(AppealAttachment.id)).where(
            AppealAttachment.workspace_id == checked.workspace_id,
            AppealAttachment.appeal_id == appeal_id,
            AppealAttachment.upload_status != "failed",
        )
        return int((await session.execute(stmt)).scalar_one())

    async def create_attachment(
        self,
        session: AsyncSession,
        *,
        attachment: AppealAttachment,
    ) -> AppealAttachment:
        """Stage a new AppealAttachment row."""
        session.add(attachment)
        await session.flush()
        await session.refresh(attachment)
        return attachment

    async def list_attachments_for_appeal(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
    ) -> list[AppealAttachment]:
        """List attachments belonging to an appeal in `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(AppealAttachment)
            .where(
                AppealAttachment.workspace_id == checked.workspace_id,
                AppealAttachment.appeal_id == appeal_id,
            )
            .order_by(AppealAttachment.created_at.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_attachment_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        appeal_id: uuid.UUID,
        attachment_id: uuid.UUID,
        for_update: bool = False,
    ) -> AppealAttachment | None:
        """Load an appeal attachment strictly scoped to workspace and appeal."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(AppealAttachment).where(
            AppealAttachment.id == attachment_id,
            AppealAttachment.appeal_id == appeal_id,
            AppealAttachment.workspace_id == checked.workspace_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_attachment_for_worker_system(
        self,
        session: AsyncSession,
        *,
        attachment_id: uuid.UUID,
    ) -> tuple[AppealAttachment, Appeal, Document] | None:
        """Worker-only lookup for validating an uploaded appeal evidence object."""
        stmt = (
            select(AppealAttachment, Appeal, Document)
            .join(Appeal, Appeal.id == AppealAttachment.appeal_id)
            .join(Document, Document.id == Appeal.document_id)
            .where(
                AppealAttachment.id == attachment_id,
                Document.deleted_at.is_(None),
            )
        )
        row = (await session.execute(stmt)).one_or_none()
        if row is None:
            return None
        return row[0], row[1], row[2]

    async def count_expired_locks_for_doc(
        self,
        session: AsyncSession,
        *,
        now: datetime,
        scope: AccessScope,
    ) -> int:
        """Helper returning count of currently active locks in workspace."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(func.count(Document.id)).where(
            Document.workspace_id == checked.workspace_id,
            Document.deleted_at.is_(None),
            Document.review_locked_until.is_not(None),
            Document.review_locked_until > now,
        )
        return int((await session.execute(stmt)).scalar_one())
