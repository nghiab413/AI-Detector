"""Repositories for Folders, Tags, Documents, and DocumentVersions (Phase 7)."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.analysis import Analysis
from app.models.campaign import Campaign
from app.models.document import Document, DocumentTag, DocumentVersion, Folder, Tag
from app.models.similarity import DocumentFingerprint
from app.models.user import User
from app.models.workspace import Workspace
from app.repositories.base import ScopedRepository
from app.schemas.document import DocumentSortLiteral, MediaKindLiteral, SubmissionStatusLiteral


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class FolderRepository(ScopedRepository):
    """Tenant-scoped SQLAlchemy queries for hierarchical workspace folders."""

    async def list_active(self, session: AsyncSession, *, scope: AccessScope) -> list[Folder]:
        """List non-deleted folders in `scope.workspace_id` ordered by depth and name."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(Folder)
            .where(Folder.workspace_id == checked.workspace_id, Folder.deleted_at.is_(None))
            .order_by(Folder.depth.asc(), func.lower(Folder.name).asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_active(
        self, session: AsyncSession, *, scope: AccessScope, folder_id: uuid.UUID
    ) -> Folder | None:
        """Fetch an active folder inside `scope.workspace_id` (enforces ownership if requested)."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Folder).where(
            Folder.id == folder_id,
            Folder.workspace_id == checked.workspace_id,
            Folder.deleted_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def name_exists(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        parent_id: uuid.UUID | None,
        name: str,
        exclude_folder_id: uuid.UUID | None = None,
    ) -> bool:
        """Check sibling folder name uniqueness case-insensitively inside parent."""
        checked = self.require_scope(scope, require_workspace=True)
        parent_cond = (
            Folder.parent_id.is_(None) if parent_id is None else Folder.parent_id == parent_id
        )
        stmt = select(Folder.id).where(
            Folder.workspace_id == checked.workspace_id,
            parent_cond,
            func.lower(Folder.name) == name.lower(),
            Folder.deleted_at.is_(None),
        )
        if exclude_folder_id is not None:
            stmt = stmt.where(Folder.id != exclude_folder_id)
        return (await session.execute(stmt.limit(1))).scalar_one_or_none() is not None

    async def list_subtree_with_depths(
        self, session: AsyncSession, *, scope: AccessScope, root_folder_id: uuid.UUID
    ) -> list[tuple[uuid.UUID, int]]:
        """Return `(folder_id, depth)` of `root_folder_id` & active descendants via CTE."""
        checked = self.require_scope(scope, require_workspace=True)
        base = (
            select(Folder.id.label("id"), Folder.depth.label("depth"))
            .where(
                Folder.id == root_folder_id,
                Folder.workspace_id == checked.workspace_id,
                Folder.deleted_at.is_(None),
            )
            .cte(name="folder_tree", recursive=True)
        )
        child = select(Folder.id, Folder.depth).where(
            Folder.parent_id == base.c.id,
            Folder.workspace_id == checked.workspace_id,
            Folder.deleted_at.is_(None),
        )
        tree = base.union_all(child)
        rows = (await session.execute(select(tree.c.id, tree.c.depth))).all()
        return [(row[0], int(row[1])) for row in rows]

    async def add(self, session: AsyncSession, folder: Folder) -> Folder:
        """Persist new folder into current transaction without committing."""
        session.add(folder)
        await session.flush()
        await session.refresh(folder)
        return folder

    async def refresh(self, session: AsyncSession, folder: Folder) -> None:
        """Flush and reload DB-managed timestamps cleanly."""
        await session.flush()
        await session.refresh(folder)

    async def adjust_subtree_depths(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        folder_ids: Sequence[uuid.UUID],
        depth_delta: int,
    ) -> None:
        """Apply depth delta to a subtree when reparenting."""
        checked = self.require_scope(scope, require_workspace=True)
        if not folder_ids or depth_delta == 0:
            return
        stmt = (
            update(Folder)
            .where(
                Folder.workspace_id == checked.workspace_id,
                Folder.id.in_(list(folder_ids)),
            )
            .values(depth=Folder.depth + depth_delta, updated_at=func.now())
        )
        await session.execute(stmt)

    async def soft_delete_subtree(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        folder_ids: Sequence[uuid.UUID],
        deleted_at: datetime,
    ) -> None:
        """Mark folders as soft-deleted cleanly."""
        checked = self.require_scope(scope, require_workspace=True)
        if not folder_ids:
            return
        stmt = (
            update(Folder)
            .where(
                Folder.workspace_id == checked.workspace_id,
                Folder.id.in_(list(folder_ids)),
                Folder.deleted_at.is_(None),
            )
            .values(deleted_at=deleted_at, updated_at=func.now())
        )
        await session.execute(stmt)


class TagRepository(ScopedRepository):
    """Tenant-scoped SQLAlchemy queries for workspace tags."""

    async def list_workspace_tags(self, session: AsyncSession, *, scope: AccessScope) -> list[Tag]:
        """List all tags inside `scope.workspace_id` ordered by name."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(Tag)
            .where(Tag.workspace_id == checked.workspace_id)
            .order_by(func.lower(Tag.name).asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_by_id(
        self, session: AsyncSession, *, scope: AccessScope, tag_id: uuid.UUID
    ) -> Tag | None:
        """Fetch tag inside `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Tag).where(Tag.id == tag_id, Tag.workspace_id == checked.workspace_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_many_by_ids(
        self, session: AsyncSession, *, scope: AccessScope, tag_ids: Sequence[uuid.UUID]
    ) -> list[Tag]:
        """Fetch existing workspace tags matching requested IDs."""
        checked = self.require_scope(scope, require_workspace=True)
        if not tag_ids:
            return []
        stmt = select(Tag).where(
            Tag.workspace_id == checked.workspace_id, Tag.id.in_(list(tag_ids))
        )
        return list((await session.execute(stmt)).scalars().all())

    async def name_exists(self, session: AsyncSession, *, scope: AccessScope, name: str) -> bool:
        """Return True if workspace tag already exists case-insensitively."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Tag.id).where(
            Tag.workspace_id == checked.workspace_id,
            func.lower(Tag.name) == name.lower(),
        )
        return (await session.execute(stmt.limit(1))).scalar_one_or_none() is not None

    async def add(self, session: AsyncSession, tag: Tag) -> Tag:
        """Persist new workspace tag without committing."""
        session.add(tag)
        await session.flush()
        await session.refresh(tag)
        return tag

    async def delete(self, session: AsyncSession, tag: Tag) -> None:
        """Delete workspace tag cleanly."""
        await session.delete(tag)
        await session.flush()


class DocumentRepository(ScopedRepository):
    """Tenant-scoped & owner-enforced queries for Documents, Versions, Dedupe & Trash."""

    async def get_workspace_active(
        self, session: AsyncSession, *, scope: AccessScope
    ) -> Workspace | None:
        """Return active workspace for `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Workspace).where(
            Workspace.id == checked.workspace_id,
            Workspace.archived_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_campaign_in_workspace(
        self, session: AsyncSession, *, scope: AccessScope, campaign_id: uuid.UUID
    ) -> Campaign | None:
        """Return Campaign belonging strictly to `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.workspace_id == checked.workspace_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_document_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        include_deleted: bool = False,
        for_update: bool = False,
    ) -> Document | None:
        """Fetch document honoring workspace tenant isolation and `scope.owner_only`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Document).where(
            Document.id == document_id,
            Document.workspace_id == checked.workspace_id,
        )
        if not include_deleted:
            stmt = stmt.where(Document.deleted_at.is_(None))
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_version_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        include_deleted: bool = False,
    ) -> tuple[Document, DocumentVersion] | None:
        """Load version + owning document enforcing tenant and owner scope."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(Document, DocumentVersion)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .where(
                Document.id == document_id,
                Document.workspace_id == checked.workspace_id,
                DocumentVersion.id == version_id,
            )
        )
        if not include_deleted:
            stmt = stmt.where(Document.deleted_at.is_(None))
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        row = (await session.execute(stmt)).first()
        return (row[0], row[1]) if row is not None else None

    async def list_versions_for_document(
        self, session: AsyncSession, *, scope: AccessScope, document_id: uuid.UUID
    ) -> list[DocumentVersion]:
        """List versions of an accessible document ordered newest version first."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(DocumentVersion)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                Document.id == document_id,
                Document.workspace_id == checked.workspace_id,
            )
        )
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        stmt = stmt.order_by(DocumentVersion.version_no.desc())
        return list((await session.execute(stmt)).scalars().all())

    async def next_version_no(self, session: AsyncSession, *, document_id: uuid.UUID) -> int:
        """Compute `MAX(version_no) + 1` (callers hold `FOR UPDATE` lock on parent Document)."""
        stmt = select(func.coalesce(func.max(DocumentVersion.version_no), 0)).where(
            DocumentVersion.document_id == document_id
        )
        current_max = int((await session.execute(stmt)).scalar_one() or 0)
        return current_max + 1

    async def add_document(self, session: AsyncSession, doc: Document) -> Document:
        """Stage new Document row without committing."""
        session.add(doc)
        await session.flush()
        return doc

    async def add_version(self, session: AsyncSession, ver: DocumentVersion) -> DocumentVersion:
        """Stage new DocumentVersion row without committing."""
        session.add(ver)
        await session.flush()
        return ver

    async def refresh_document(self, session: AsyncSession, doc: Document) -> None:
        """Flush and reload Document timestamps cleanly."""
        await session.flush()
        await session.refresh(doc)

    async def refresh_version(self, session: AsyncSession, ver: DocumentVersion) -> None:
        """Flush and reload DocumentVersion cleanly."""
        await session.flush()
        await session.refresh(ver)

    async def replace_document_tags(
        self, session: AsyncSession, *, document_id: uuid.UUID, tag_ids: Sequence[uuid.UUID]
    ) -> None:
        """Replace all tags attached to `document_id` atomically."""
        await session.execute(delete(DocumentTag).where(DocumentTag.document_id == document_id))
        for tag_id in tag_ids:
            session.add(DocumentTag(document_id=document_id, tag_id=tag_id))
        await session.flush()

    async def load_tags_map(
        self, session: AsyncSession, *, document_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, list[Tag]]:
        """Batch-load Tag lists keyed by document_id."""
        result: dict[uuid.UUID, list[Tag]] = {doc_id: [] for doc_id in document_ids}
        if not document_ids:
            return result
        stmt = (
            select(DocumentTag.document_id, Tag)
            .join(Tag, Tag.id == DocumentTag.tag_id)
            .where(DocumentTag.document_id.in_(list(document_ids)))
            .order_by(func.lower(Tag.name).asc())
        )
        for doc_id, tag in (await session.execute(stmt)).all():
            result.setdefault(doc_id, []).append(tag)
        return result

    async def load_owner_names_map(
        self, session: AsyncSession, *, user_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, str]:
        """Batch-load display_name/email fallback for document owners."""
        if not user_ids:
            return {}
        stmt = select(User.id, User.display_name, User.email).where(
            User.id.in_(list(set(user_ids)))
        )
        out: dict[uuid.UUID, str] = {}
        for uid, display_name, email in (await session.execute(stmt)).all():
            out[uid] = str(display_name or email)
        return out

    async def load_versions_map(
        self, session: AsyncSession, *, version_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, DocumentVersion]:
        """Batch-load DocumentVersion rows keyed by version ID."""
        if not version_ids:
            return {}
        stmt = select(DocumentVersion).where(DocumentVersion.id.in_(list(set(version_ids))))
        rows = (await session.execute(stmt)).scalars().all()
        return {row.id: row for row in rows}

    async def list_versions_for_documents(
        self, session: AsyncSession, *, document_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, list[DocumentVersion]]:
        """Batch-load ALL versions for given document IDs ordered newest first."""
        out: dict[uuid.UUID, list[DocumentVersion]] = {doc_id: [] for doc_id in document_ids}
        if not document_ids:
            return out
        stmt = (
            select(DocumentVersion)
            .where(DocumentVersion.document_id.in_(list(document_ids)))
            .order_by(DocumentVersion.version_no.asc())
        )
        for ver in (await session.execute(stmt)).scalars().all():
            out.setdefault(ver.document_id, []).append(ver)
        return out

    async def get_user_storage_usage(
        self, session: AsyncSession, *, scope: AccessScope
    ) -> tuple[int, int]:
        """Return `(doc_count, total_version_bytes)` belonging to `scope.actor_id` in workspace."""
        checked = self.require_scope(scope, require_workspace=True)
        doc_count_stmt = select(func.count(Document.id)).where(
            Document.workspace_id == checked.workspace_id,
            Document.owner_id == checked.actor_id,
        )
        doc_count = int((await session.execute(doc_count_stmt)).scalar_one() or 0)
        bytes_stmt = (
            select(func.coalesce(func.sum(DocumentVersion.size_bytes), 0))
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                Document.workspace_id == checked.workspace_id,
                Document.owner_id == checked.actor_id,
                DocumentVersion.upload_status != "failed",
            )
        )
        total_bytes = int((await session.execute(bytes_stmt)).scalar_one() or 0)
        return doc_count, total_bytes

    async def has_final_in_folders(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        folder_ids: Sequence[uuid.UUID],
    ) -> bool:
        """Check whether any active finalized document sits inside `folder_ids`."""
        checked = self.require_scope(scope, require_workspace=True)
        if not folder_ids:
            return False
        stmt = select(Document.id).where(
            Document.workspace_id == checked.workspace_id,
            Document.folder_id.in_(list(folder_ids)),
            Document.deleted_at.is_(None),
            Document.is_final.is_(True),
        )
        return (await session.execute(stmt.limit(1))).scalar_one_or_none() is not None

    async def soft_delete_in_folders(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        folder_ids: Sequence[uuid.UUID],
        deleted_by: uuid.UUID,
        deleted_at: datetime,
        purge_after: datetime,
    ) -> None:
        """Soft-delete non-deleted documents inside `folder_ids` cleanly."""
        checked = self.require_scope(scope, require_workspace=True)
        if not folder_ids:
            return
        stmt = (
            update(Document)
            .where(
                Document.workspace_id == checked.workspace_id,
                Document.folder_id.in_(list(folder_ids)),
                Document.deleted_at.is_(None),
            )
            .values(
                deleted_at=deleted_at,
                deleted_by=deleted_by,
                purge_after=purge_after,
                updated_at=func.now(),
            )
        )
        await session.execute(stmt)

    async def search_documents_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        q: str | None,
        campaign_id: uuid.UUID | None,
        folder_id: uuid.UUID | None,
        root_folder_only: bool,
        tag_ids: Sequence[uuid.UUID],
        status_filter: SubmissionStatusLiteral | None,
        media_kind: MediaKindLiteral | None,
        is_late: bool | None,
        owner_filter: uuid.UUID | None,
        has_duplicate: bool | None,
        date_from: datetime | None,
        date_to: datetime | None,
        sort_by: DocumentSortLiteral,
        limit: int,
        offset: int,
    ) -> tuple[list[Document], int]:
        """Multi-criteria search over active documents using whitelisted SQL sort."""
        checked = self.require_scope(scope, require_workspace=True)
        filters = [
            Document.workspace_id == checked.workspace_id,
            Document.deleted_at.is_(None),
        ]
        if checked.owner_only:
            filters.append(Document.owner_id == checked.actor_id)
        elif owner_filter is not None:
            filters.append(Document.owner_id == owner_filter)

        if campaign_id is not None:
            filters.append(Document.campaign_id == campaign_id)
        if root_folder_only:
            filters.append(Document.folder_id.is_(None))
        elif folder_id is not None:
            filters.append(Document.folder_id == folder_id)
        if status_filter is not None:
            filters.append(Document.submission_status == status_filter)
        if is_late is not None:
            filters.append(Document.is_late.is_(is_late))
        if has_duplicate is not None and not checked.owner_only:
            filters.append(Document.has_cross_author_duplicate.is_(has_duplicate))
        if date_from is not None:
            filters.append(Document.created_at >= date_from)
        if date_to is not None:
            filters.append(Document.created_at <= date_to)
        if media_kind is not None:
            filters.append(DocumentVersion.media_kind == media_kind)

        if q:
            cleaned_q = q.strip()
            escaped = _escape_like(cleaned_q)
            is_hex_hash = len(cleaned_q) >= 8 and all(
                ch in "0123456789abcdefABCDEF" for ch in cleaned_q
            )
            if is_hex_hash:
                filters.append(
                    or_(
                        Document.title.ilike(f"%{escaped}%", escape="\\"),
                        DocumentVersion.sha256.ilike(f"{cleaned_q.lower()}%", escape="\\"),
                    )
                )
            else:
                filters.append(Document.title.ilike(f"%{escaped}%", escape="\\"))

        if tag_ids:
            for tid in tag_ids:
                tag_exists = (
                    select(DocumentTag.document_id)
                    .where(DocumentTag.document_id == Document.id, DocumentTag.tag_id == tid)
                    .exists()
                )
                filters.append(tag_exists)

        count_stmt = (
            select(func.count(Document.id))
            .select_from(Document)
            .outerjoin(DocumentVersion, DocumentVersion.id == Document.current_version_id)
            .where(*filters)
        )
        total = int((await session.execute(count_stmt)).scalar_one() or 0)

        order_map = {
            "created_at_desc": (Document.created_at.desc(), Document.id.desc()),
            "created_at_asc": (Document.created_at.asc(), Document.id.asc()),
            "updated_at_desc": (Document.updated_at.desc(), Document.id.desc()),
            "title_asc": (func.lower(Document.title).asc(), Document.id.asc()),
            "title_desc": (func.lower(Document.title).desc(), Document.id.desc()),
            "size_desc": (
                func.coalesce(DocumentVersion.size_bytes, 0).desc(),
                Document.id.desc(),
            ),
            "size_asc": (
                func.coalesce(DocumentVersion.size_bytes, 0).asc(),
                Document.id.asc(),
            ),
        }
        rows_stmt = (
            select(Document)
            .outerjoin(DocumentVersion, DocumentVersion.id == Document.current_version_id)
            .where(*filters)
            .order_by(*order_map[sort_by])
            .limit(limit)
            .offset(offset)
        )
        items = list((await session.execute(rows_stmt)).scalars().all())
        return items, total

    async def list_trash_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        limit: int,
        offset: int,
    ) -> tuple[list[Document], int]:
        """List soft-deleted documents in Trash strictly scoped to tenant & owner."""
        checked = self.require_scope(scope, require_workspace=True)
        filters = [Document.workspace_id == checked.workspace_id, Document.deleted_at.is_not(None)]
        if checked.owner_only:
            filters.append(Document.owner_id == checked.actor_id)
        total = int(
            (await session.execute(select(func.count(Document.id)).where(*filters))).scalar_one()
            or 0
        )
        rows = (
            (
                await session.execute(
                    select(Document)
                    .where(*filters)
                    .order_by(Document.deleted_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return list(rows), total

    async def active_title_exists(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        folder_id: uuid.UUID | None,
        owner_id: uuid.UUID,
        title: str,
        exclude_doc_id: uuid.UUID | None = None,
    ) -> bool:
        """Detect case-insensitive active title collision in folder for clean restore/copy."""
        checked = self.require_scope(scope, require_workspace=True)
        folder_cond = (
            Document.folder_id.is_(None) if folder_id is None else Document.folder_id == folder_id
        )
        stmt = select(Document.id).where(
            Document.workspace_id == checked.workspace_id,
            folder_cond,
            Document.owner_id == owner_id,
            func.lower(Document.title) == title.lower(),
            Document.deleted_at.is_(None),
        )
        if exclude_doc_id is not None:
            stmt = stmt.where(Document.id != exclude_doc_id)
        return (await session.execute(stmt.limit(1))).scalar_one_or_none() is not None

    async def list_documents_by_ids_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_ids: Sequence[uuid.UUID],
    ) -> list[Document]:
        """Load active documents inside `scope.workspace_id` honoring `scope.owner_only`."""
        checked = self.require_scope(scope, require_workspace=True)
        if not document_ids:
            return []
        stmt = select(Document).where(
            Document.workspace_id == checked.workspace_id,
            Document.id.in_(list(document_ids)),
            Document.deleted_at.is_(None),
        )
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        return list((await session.execute(stmt)).scalars().all())

    async def delete_document_row(self, session: AsyncSession, doc: Document) -> None:
        """Permanently delete Document plus submission fingerprints & cascaded version rows."""
        await session.execute(
            delete(DocumentFingerprint).where(
                DocumentFingerprint.source_type == "submission",
                DocumentFingerprint.document_id == doc.id,
            )
        )
        await session.delete(doc)
        await session.flush()

    async def find_campaign_hash_matches_system(
        self,
        session: AsyncSession,
        *,
        campaign_id: uuid.UUID,
        sha256_lower: str,
        exclude_version_id: uuid.UUID,
    ) -> list[tuple[uuid.UUID, uuid.UUID]]:
        """Worker/system dedupe lookup returning `(doc_id, owner_id)` for matching SHA-256."""
        stmt = (
            select(Document.id, Document.owner_id)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .where(
                Document.campaign_id == campaign_id,
                Document.deleted_at.is_(None),
                DocumentVersion.upload_status == "validated",
                DocumentVersion.id != exclude_version_id,
                func.lower(DocumentVersion.sha256) == sha256_lower.lower(),
            )
        )
        return [(row[0], row[1]) for row in (await session.execute(stmt)).all()]

    async def list_expired_trash_system(
        self, session: AsyncSession, *, now: datetime, limit: int = 200
    ) -> list[Document]:
        """Worker/system cron lookup for Trash items past `purge_after`."""
        stmt = (
            select(Document)
            .where(
                Document.deleted_at.is_not(None),
                Document.purge_after.is_not(None),
                Document.purge_after <= now,
            )
            .order_by(Document.purge_after.asc())
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    async def list_version_storage_keys_system(
        self, session: AsyncSession, *, document_id: uuid.UUID
    ) -> list[str]:
        """Worker/system lookup collecting every S3 object key owned by `document_id`."""
        stmt = select(
            DocumentVersion.id,
            DocumentVersion.object_key,
            DocumentVersion.extracted_text_key,
        ).where(DocumentVersion.document_id == document_id)
        keys: list[str] = []
        version_ids: list[uuid.UUID] = []
        for ver_id, obj_key, text_key in (await session.execute(stmt)).all():
            version_ids.append(ver_id)
            if obj_key:
                keys.append(str(obj_key))
            if text_key:
                keys.append(str(text_key))
        if version_ids:
            ela_stmt = select(Analysis.ela_artifact_key).where(
                Analysis.document_version_id.in_(version_ids),
                Analysis.ela_artifact_key.is_not(None),
            )
            for (ela_key,) in (await session.execute(ela_stmt)).all():
                if ela_key:
                    keys.append(str(ela_key))
        return list(dict.fromkeys(keys))

    async def get_stats_by_campaign_ids(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        campaign_ids: Sequence[uuid.UUID],
    ) -> dict[uuid.UUID, tuple[int, int, int, int]]:
        """Compute live `(total, submitted, flagged, reviewed)` counts per campaign."""
        checked = self.require_scope(scope)
        if not campaign_ids:
            return {}
        stmt = (
            select(Document.campaign_id, Document.submission_status, func.count(Document.id))
            .where(
                Document.campaign_id.in_(list(campaign_ids)),
                Document.deleted_at.is_(None),
            )
            .group_by(Document.campaign_id, Document.submission_status)
        )
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        rows = (await session.execute(stmt)).all()
        counts: dict[uuid.UUID, list[int]] = {}
        for cid, sub_status, cnt in rows:
            if cid is None:
                continue
            bucket = counts.setdefault(cid, [0, 0, 0, 0])
            n = int(cnt)
            bucket[0] += n
            bucket[1] += n
            if sub_status == "flagged":
                bucket[2] += n
            elif sub_status in ("approved", "rejected"):
                bucket[3] += n
        return {cid: (b[0], b[1], b[2], b[3]) for cid, b in counts.items()}
