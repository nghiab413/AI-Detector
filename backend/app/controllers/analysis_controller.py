"""Analysis controller owning HTTP status codes, transactions, and post-commit dispatch."""

import uuid

from fastapi import Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.i18n import get_current_locale, normalize_locale
from app.core.policy import AccessScope
from app.models.user import User
from app.schemas.analysis import (
    AnalysisResult,
    AnalysisSortBy,
    AnalysisStatus,
    CampaignBatchRerunOut,
    CreateAnalysisRequest,
    DocumentCompareOut,
    PaginatedAnalyses,
    RerunAnalysisOut,
    RerunAnalysisRequest,
    RevisionSuggestionListOut,
    SortOrder,
    VersionAnalysisHistoryOut,
)
from app.schemas.file import FileCategory
from app.services.analyses import AnalysisService
from app.services.auth import RequestContext


class AnalysisController:
    """Orchestrates AnalysisService calls and DB transactions."""

    def __init__(self, *, session: AsyncSession, service: AnalysisService) -> None:
        self._session = session
        self._service = service

    async def _commit_if_dirty(self) -> None:
        if self._session.in_transaction():
            await self._session.commit()

    async def create_analysis(
        self,
        *,
        user: User,
        payload: CreateAnalysisRequest,
        response: Response,
    ) -> AnalysisResult:
        """Create or return idempotent analysis, commit, and enqueue worker job."""
        try:
            result, created_new = await self._service.create_analysis(
                self._session, user=user, payload=payload
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        if created_new:
            output_lang = normalize_locale(payload.output_language or get_current_locale())
            await self._service.enqueue_analysis(result.id, output_language=output_lang)

        if not created_new and result.status == "done":
            response.status_code = status.HTTP_200_OK
        else:
            response.status_code = status.HTTP_202_ACCEPTED
        return result

    async def list_analyses(
        self,
        *,
        user: User,
        analysis_status: AnalysisStatus | None = None,
        file_category: FileCategory | None = None,
        sort_by: AnalysisSortBy = "created_at",
        sort_order: SortOrder = "desc",
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedAnalyses:
        """List owner-scoped analyses across File v1 & DocumentVersion v2."""
        return await self._service.list_analyses(
            self._session,
            user=user,
            analysis_status=analysis_status,
            file_category=file_category,
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
            offset=offset,
        )

    async def get_analysis(
        self, *, user: User, analysis_id: uuid.UUID, ctx: RequestContext | None = None
    ) -> AnalysisResult:
        """Return single accessible analysis with signed overlay URLs & role-redacted EXIF."""
        result = await self._service.get_analysis(
            self._session, user=user, analysis_id=analysis_id, ctx=ctx
        )
        await self._commit_if_dirty()
        return result

    async def list_version_analyses(
        self,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        ctx: RequestContext,
    ) -> VersionAnalysisHistoryOut:
        """List all AI analysis runs (`run_no` desc) for a DocumentVersion."""
        result = await self._service.list_version_analyses(
            self._session,
            user=user,
            document_id=document_id,
            version_id=version_id,
            ctx=ctx,
        )
        await self._commit_if_dirty()
        return result

    async def rerun_version_analysis(
        self,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        payload: RerunAnalysisRequest | None,
        ctx: RequestContext,
    ) -> RerunAnalysisOut:
        """Create non-overwriting `run_no + 1` AI scan, commit, and dispatch worker."""
        try:
            out = await self._service.rerun_version_analysis(
                self._session,
                user=user,
                document_id=document_id,
                version_id=version_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        await self._service.dispatch_pending_tickets()
        return out

    async def rerun_by_analysis_id(
        self,
        *,
        user: User,
        analysis_id: uuid.UUID,
        payload: RerunAnalysisRequest | None,
        ctx: RequestContext,
    ) -> RerunAnalysisOut:
        """Trigger a new `run_no` re-run from an existing analysis ID."""
        try:
            out = await self._service.rerun_by_analysis_id(
                self._session,
                user=user,
                analysis_id=analysis_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        await self._service.dispatch_pending_tickets()
        return out

    async def rerun_campaign_analyses(
        self,
        *,
        scope: AccessScope,
        user: User,
        campaign_id: uuid.UUID,
        payload: RerunAnalysisRequest | None,
        ctx: RequestContext,
    ) -> CampaignBatchRerunOut:
        """Batch re-run validated non-final submissions in a campaign."""
        try:
            out = await self._service.rerun_campaign_analyses(
                self._session,
                scope=scope,
                user=user,
                campaign_id=campaign_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        await self._service.dispatch_pending_tickets()
        return out

    async def list_revision_suggestions(
        self, *, user: User, analysis_id: uuid.UUID, ctx: RequestContext
    ) -> RevisionSuggestionListOut:
        """Return safe originality revision advisories for an accessible analysis."""
        result = await self._service.list_revision_suggestions(
            self._session, user=user, analysis_id=analysis_id, ctx=ctx
        )
        await self._commit_if_dirty()
        return result

    async def compare_document_versions(
        self,
        *,
        user: User,
        document_id: uuid.UUID,
        v1_id: uuid.UUID,
        v2_id: uuid.UUID,
        ctx: RequestContext,
    ) -> DocumentCompareOut:
        """Compare AI score deltas, signals & text diffs across two versions."""
        result = await self._service.compare_document_versions(
            self._session,
            user=user,
            document_id=document_id,
            v1_id=v1_id,
            v2_id=v2_id,
            ctx=ctx,
        )
        await self._commit_if_dirty()
        return result

    async def delete_analysis(
        self, *, user: User, analysis_id: uuid.UUID, ctx: RequestContext
    ) -> Response:
        """Delete an owned analysis and commit transaction."""
        try:
            await self._service.delete_analysis(
                self._session, user=user, analysis_id=analysis_id, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)
