"""Analysis controller owning HTTP status codes, transactions, and post-commit enqueue."""

import uuid

from fastapi import Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.i18n import get_current_locale, normalize_locale
from app.models.user import User
from app.schemas.analysis import (
    AnalysisResult,
    AnalysisSortBy,
    AnalysisStatus,
    CreateAnalysisRequest,
    PaginatedAnalyses,
    SortOrder,
)
from app.schemas.file import FileCategory
from app.services.analyses import AnalysisService
from app.services.auth import RequestContext


class AnalysisController:
    """Orchestrates AnalysisService calls and DB transactions."""

    def __init__(self, *, session: AsyncSession, service: AnalysisService) -> None:
        self._session = session
        self._service = service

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
        """List owner-scoped analyses."""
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

    async def get_analysis(self, *, user: User, analysis_id: uuid.UUID) -> AnalysisResult:
        """Return single owned analysis with signed overlay URLs."""
        return await self._service.get_analysis(self._session, user=user, analysis_id=analysis_id)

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
