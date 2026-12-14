"""Similarity & Reference Library controllers (Layer 2: authz, tx, DTO mapping)."""

import uuid

from fastapi import Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.user import User
from app.schemas.analysis import RerunAnalysisRequest
from app.schemas.similarity import (
    CitationDecisionOut,
    CitationDecisionRequest,
    PaginatedReferencesOut,
    ReferenceDocumentOut,
    ReferenceUploadCompleteRequest,
    ReferenceUploadInitOut,
    ReferenceUploadInitRequest,
    SimilarityRerunOut,
    SimilarityResultOut,
    SimilaritySourcePreviewOut,
)
from app.services.auth import RequestContext
from app.services.references import ReferenceService
from app.services.similarity import SimilarityService


class SimilarityController:
    """Orchestrates SimilarityService calls and DB transactions."""

    def __init__(self, *, session: AsyncSession, service: SimilarityService) -> None:
        self._session = session
        self._service = service

    async def _commit_if_dirty(self) -> None:
        if self._session.in_transaction():
            await self._session.commit()

    async def get_version_similarity(
        self,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        run_no: int | None = None,
        ctx: RequestContext | None = None,
    ) -> SimilarityResultOut:
        """Return role-filtered similarity report and commit any admin read audit."""
        try:
            out = await self._service.get_version_similarity(
                self._session,
                user=user,
                document_id=document_id,
                version_id=version_id,
                run_no=run_no,
                ctx=ctx,
            )
            await self._commit_if_dirty()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def rerun_version_similarity(
        self,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        payload: RerunAnalysisRequest | None = None,
        ctx: RequestContext | None = None,
    ) -> SimilarityRerunOut:
        """Stage a non-overwriting similarity rerun, commit DB, and enqueue worker."""
        try:
            out, ticket = await self._service.rerun_version_similarity(
                self._session,
                user=user,
                document_id=document_id,
                version_id=version_id,
                output_language=payload.output_language if payload is not None else None,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        await self._service.dispatch_ticket(ticket)
        return out

    async def update_citation_decision(
        self,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        match_id: uuid.UUID,
        payload: CitationDecisionRequest,
        ctx: RequestContext | None = None,
    ) -> CitationDecisionOut:
        """Toggle Reviewer accepted valid citation status and recompute effective score."""
        try:
            out = await self._service.update_citation_decision(
                self._session,
                user=user,
                document_id=document_id,
                version_id=version_id,
                match_id=match_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def get_match_source_preview(
        self,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        match_id: uuid.UUID,
        ctx: RequestContext | None = None,
    ) -> SimilaritySourcePreviewOut:
        """Return aligned full text for Side-by-Side review (Reviewers only)."""
        try:
            out = await self._service.get_match_source_preview(
                self._session,
                user=user,
                document_id=document_id,
                version_id=version_id,
                match_id=match_id,
                ctx=ctx,
            )
            await self._commit_if_dirty()
            return out
        except Exception:
            await self._session.rollback()
            raise


class ReferenceController:
    """Orchestrates Workspace Reference Library CRUD, uploads, and index dispatch."""

    def __init__(self, *, session: AsyncSession, service: ReferenceService) -> None:
        self._session = session
        self._service = service

    async def list_references(
        self,
        *,
        scope: AccessScope,
        search_query: str | None = None,
        status_filter: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedReferencesOut:
        """List active workspace reference corpus items."""
        return await self._service.list_references(
            self._session,
            scope=scope,
            search_query=search_query,
            status_filter=status_filter,
            limit=limit,
            offset=offset,
        )

    async def init_reference_upload(
        self,
        *,
        scope: AccessScope,
        actor: User,
        payload: ReferenceUploadInitRequest,
        ctx: RequestContext | None = None,
    ) -> ReferenceUploadInitOut:
        """Allocate server S3 key & presigned PUT URL for a new reference item."""
        try:
            out = await self._service.init_reference_upload(
                self._session, scope=scope, actor=actor, payload=payload, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def complete_reference_upload(
        self,
        *,
        scope: AccessScope,
        actor: User,
        reference_id: uuid.UUID,
        payload: ReferenceUploadCompleteRequest | None = None,
        ctx: RequestContext | None = None,
    ) -> ReferenceDocumentOut:
        """Confirm upload in RustFS and enqueue incremental winnowing/image indexer."""
        try:
            out, ticket = await self._service.complete_reference_upload(
                self._session,
                scope=scope,
                actor=actor,
                reference_id=reference_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        await self._service.dispatch_ticket(ticket)
        return out

    async def delete_reference(
        self,
        *,
        scope: AccessScope,
        actor: User,
        reference_id: uuid.UUID,
        ctx: RequestContext | None = None,
    ) -> Response:
        """Delete reference DB row + fingerprints inside TX, then purge RustFS & cache."""
        try:
            keys, ws_id = await self._service.delete_reference(
                self._session, scope=scope, actor=actor, reference_id=reference_id, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        await self._service.cleanup_deleted_reference(keys=keys, workspace_id=ws_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
