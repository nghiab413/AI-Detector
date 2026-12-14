"""Layer 2: Folders, Tags, Documents, Versions, Clipboard & Trash controller."""

import uuid
from datetime import datetime

from fastapi import Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.user import User
from app.schemas.document import (
    ClipboardRequest,
    ClipboardResultOut,
    DocumentOut,
    DocumentSortLiteral,
    DocumentUpdateRequest,
    DocumentUploadInitRequest,
    DocumentUploadInitResponse,
    DocumentUploadSlotOut,
    DocumentVersionDownloadOut,
    DocumentVersionInitRequest,
    DocumentVersionListResponse,
    DocumentVersionOut,
    FolderCreateRequest,
    FolderListResponse,
    FolderOut,
    FolderUpdateRequest,
    MediaKindLiteral,
    PaginatedDocuments,
    SubmissionStatusLiteral,
    TagCreateRequest,
    TagListResponse,
    TagOut,
    TrashListResponse,
)
from app.schemas.file import UpdateFileDisclosureRequest
from app.services.auth import RequestContext
from app.services.documents import DocumentService


class DocumentController:
    """Orchestrate DocumentService operations, DB transactions, and post-commit jobs/S3."""

    def __init__(self, *, session: AsyncSession, service: DocumentService) -> None:
        self._session = session
        self._service = service

    # --- Folders ---

    async def list_folders(self, *, scope: AccessScope) -> FolderListResponse:
        """List active folders in scoped workspace."""
        return await self._service.list_folders(self._session, scope=scope)

    async def create_folder(
        self,
        *,
        scope: AccessScope,
        actor: User,
        payload: FolderCreateRequest,
        ctx: RequestContext,
    ) -> FolderOut:
        """Create workspace folder and commit transaction."""
        try:
            out = await self._service.create_folder(
                self._session, scope=scope, actor=actor, payload=payload, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def update_folder(
        self,
        *,
        scope: AccessScope,
        actor: User,
        folder_id: uuid.UUID,
        payload: FolderUpdateRequest,
        ctx: RequestContext,
    ) -> FolderOut:
        """Rename/move folder with cycle and depth validation."""
        try:
            out = await self._service.update_folder(
                self._session,
                scope=scope,
                actor=actor,
                folder_id=folder_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def delete_folder(
        self,
        *,
        scope: AccessScope,
        actor: User,
        folder_id: uuid.UUID,
        ctx: RequestContext,
    ) -> Response:
        """Soft-delete folder subtree & move contained docs into Trash."""
        try:
            await self._service.delete_folder(
                self._session, scope=scope, actor=actor, folder_id=folder_id, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # --- Tags ---

    async def list_tags(self, *, scope: AccessScope) -> TagListResponse:
        """List workspace tags."""
        return await self._service.list_tags(self._session, scope=scope)

    async def create_tag(
        self,
        *,
        scope: AccessScope,
        actor: User,
        payload: TagCreateRequest,
        ctx: RequestContext,
    ) -> TagOut:
        """Create workspace tag cleanly."""
        try:
            out = await self._service.create_tag(
                self._session, scope=scope, actor=actor, payload=payload, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def delete_tag(
        self,
        *,
        scope: AccessScope,
        actor: User,
        tag_id: uuid.UUID,
        ctx: RequestContext,
    ) -> Response:
        """Delete workspace tag cleanly."""
        try:
            await self._service.delete_tag(
                self._session, scope=scope, actor=actor, tag_id=tag_id, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # --- Batch Upload, Versioning, Complete ---

    async def init_batch_upload(
        self,
        *,
        scope: AccessScope,
        actor: User,
        payload: DocumentUploadInitRequest,
        ctx: RequestContext,
    ) -> DocumentUploadInitResponse:
        """Create batch of documents + presigned PUT slots cleanly."""
        try:
            out = await self._service.init_batch_upload(
                self._session, scope=scope, actor=actor, payload=payload, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def init_new_version(
        self,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        payload: DocumentVersionInitRequest,
        ctx: RequestContext,
    ) -> DocumentUploadSlotOut:
        """Allocate next monotonic version upload slot on existing document."""
        try:
            out = await self._service.init_new_version(
                self._session,
                scope=scope,
                actor=actor,
                document_id=document_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def complete_version(
        self,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        ctx: RequestContext,
    ) -> DocumentVersionOut:
        """Mark upload complete, commit DB transaction, then enqueue worker validation."""
        try:
            out = await self._service.complete_version_upload(
                self._session,
                scope=scope,
                actor=actor,
                document_id=document_id,
                version_id=version_id,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        await self._service.enqueue_version_validation(str(out.id))
        return out

    # --- Search, Detail, Versions, Update, Download ---

    async def list_documents(
        self,
        *,
        scope: AccessScope,
        q: str | None,
        campaign_id: uuid.UUID | None,
        folder_id_raw: str | None,
        tag_ids: list[uuid.UUID],
        status_filter: SubmissionStatusLiteral | None,
        media_kind: MediaKindLiteral | None,
        is_late: bool | None,
        owner_id: uuid.UUID | None,
        has_duplicate: bool | None,
        date_from: datetime | None,
        date_to: datetime | None,
        sort_by: DocumentSortLiteral,
        limit: int,
        offset: int,
    ) -> PaginatedDocuments:
        """Search documents with multi-criteria query filters and whitelisted sort."""
        return await self._service.list_documents(
            self._session,
            scope=scope,
            q=q,
            campaign_id=campaign_id,
            folder_id_raw=folder_id_raw,
            tag_ids=tag_ids,
            status_filter=status_filter,
            media_kind=media_kind,
            is_late=is_late,
            owner_id=owner_id,
            has_duplicate=has_duplicate,
            date_from=date_from,
            date_to=date_to,
            sort_by=sort_by,
            limit=limit,
            offset=offset,
        )

    async def get_document(
        self,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        ctx: RequestContext,
    ) -> DocumentOut:
        """Fetch document detail and persist admin audit log if admin read."""
        try:
            out = await self._service.get_document(
                self._session, scope=scope, actor=actor, document_id=document_id, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def list_versions(
        self, *, scope: AccessScope, document_id: uuid.UUID
    ) -> DocumentVersionListResponse:
        """List document upload versions newest first."""
        return await self._service.list_versions(
            self._session, scope=scope, document_id=document_id
        )

    async def get_version_download_url(
        self,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        ctx: RequestContext,
    ) -> DocumentVersionDownloadOut:
        """Issue short-lived attachment presigned GET URL."""
        try:
            out = await self._service.get_version_download_url(
                self._session,
                scope=scope,
                actor=actor,
                document_id=document_id,
                version_id=version_id,
                ctx=ctx,
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def update_version_disclosure(
        self,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        payload: UpdateFileDisclosureRequest,
        ctx: RequestContext,
    ) -> DocumentVersionOut:
        """Declare or update AI usage transparency disclosure on a document version."""
        try:
            out = await self._service.update_version_disclosure(
                self._session,
                scope=scope,
                actor=actor,
                document_id=document_id,
                version_id=version_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def update_document(
        self,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        payload: DocumentUpdateRequest,
        ctx: RequestContext,
    ) -> DocumentOut:
        """Rename, move, or re-tag document."""
        try:
            out = await self._service.update_document(
                self._session,
                scope=scope,
                actor=actor,
                document_id=document_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def execute_clipboard(
        self,
        *,
        scope: AccessScope,
        actor: User,
        payload: ClipboardRequest,
        ctx: RequestContext,
    ) -> ClipboardResultOut:
        """Copy or move selected documents atomically inside workspace."""
        try:
            out = await self._service.execute_clipboard(
                self._session, scope=scope, actor=actor, payload=payload, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    # --- Trash ---

    async def soft_delete_document(
        self,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        ctx: RequestContext,
    ) -> DocumentOut:
        """Move document into Trash cleanly."""
        try:
            out = await self._service.soft_delete_document(
                self._session, scope=scope, actor=actor, document_id=document_id, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def list_trash(self, *, scope: AccessScope, limit: int, offset: int) -> TrashListResponse:
        """List workspace Trash items."""
        return await self._service.list_trash(
            self._session, scope=scope, limit=limit, offset=offset
        )

    async def restore_from_trash(
        self,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        ctx: RequestContext,
    ) -> DocumentOut:
        """Restore document from Trash before purge expiry."""
        try:
            out = await self._service.restore_from_trash(
                self._session, scope=scope, actor=actor, document_id=document_id, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def purge_from_trash(
        self,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        ctx: RequestContext,
    ) -> Response:
        """Permanently purge Trash document from DB then remove RustFS objects."""
        try:
            s3_keys = await self._service.purge_document(
                self._session, scope=scope, actor=actor, document_id=document_id, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        await self._service.delete_storage_keys(s3_keys, workspace_id=scope.workspace_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
