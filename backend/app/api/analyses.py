"""Analysis & report HTTP router (thin HTTP layer, zero business logic)."""

import uuid
from datetime import date
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_analysis_service, get_current_user, get_request_context
from app.db.session import get_db_session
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

analyses_router = APIRouter(prefix="/analyses", tags=["analyses"])

DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]
AnalysisServiceDep = Annotated[AnalysisService, Depends(get_analysis_service)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]


@analyses_router.post(
    "",
    response_model=AnalysisResult,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_analysis(
    payload: CreateAnalysisRequest,
    response: Response,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    analysis_service: AnalysisServiceDep,
) -> AnalysisResult:
    """Enqueue an analysis for an owned ready file (idempotent per file + algorithm_version)."""
    result, created_new = await analysis_service.create_analysis(
        session, user=current_user, payload=payload
    )
    if not created_new and result.status == "done":
        response.status_code = status.HTTP_200_OK
    else:
        response.status_code = status.HTTP_202_ACCEPTED
    return result


@analyses_router.get("", response_model=PaginatedAnalyses)
async def list_analyses(
    current_user: CurrentUserDep,
    session: DbSessionDep,
    analysis_service: AnalysisServiceDep,
    analysis_status: Annotated[AnalysisStatus | None, Query(alias="status")] = None,
    file_category: Annotated[FileCategory | None, Query()] = None,
    sort_by: Annotated[AnalysisSortBy, Query()] = "created_at",
    sort_order: Annotated[SortOrder, Query()] = "desc",
    search: Annotated[str | None, Query(min_length=1, max_length=255)] = None,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    confidence_min: Annotated[float | None, Query(ge=0, le=100)] = None,
    confidence_max: Annotated[float | None, Query(ge=0, le=100)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedAnalyses:
    """List analyses owned strictly by the authenticated user."""
    return await analysis_service.list_analyses(
        session,
        user=current_user,
        analysis_status=analysis_status,
        file_category=file_category,
        sort_by=sort_by,
        sort_order=sort_order,
        search=search,
        date_from=date_from,
        date_to=date_to,
        confidence_min=confidence_min,
        confidence_max=confidence_max,
        limit=limit,
        offset=offset,
    )


@analyses_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_all_analyses(
    current_user: CurrentUserDep,
    session: DbSessionDep,
    analysis_service: AnalysisServiceDep,
    ctx: RequestCtxDep,
) -> Response:
    """Delete every owned analysis and derived artifact for the current account."""
    await analysis_service.delete_all_analyses(session, user=current_user, ctx=ctx)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@analyses_router.get("/{analysis_id}", response_model=AnalysisResult)
async def get_analysis(
    analysis_id: uuid.UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    analysis_service: AnalysisServiceDep,
) -> AnalysisResult:
    """Return full analysis result and fresh short-lived presigned overlay URLs (404 on IDOR)."""
    return await analysis_service.get_analysis(session, user=current_user, analysis_id=analysis_id)


@analyses_router.get("/{analysis_id}/report.pdf")
async def export_analysis_report(
    analysis_id: uuid.UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    analysis_service: AnalysisServiceDep,
) -> Response:
    """Download a PDF report for an owned completed analysis."""
    pdf_bytes, filename = await analysis_service.export_analysis_report(
        session,
        user=current_user,
        analysis_id=analysis_id,
    )
    safe_name = quote(filename.replace("/", "_").replace("\\", "_"))
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}-report.pdf",
        },
    )


@analyses_router.delete("/{analysis_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_analysis(
    analysis_id: uuid.UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    analysis_service: AnalysisServiceDep,
    ctx: RequestCtxDep,
) -> Response:
    """Delete an owned analysis, its signals, and derived overlays from RustFS."""
    await analysis_service.delete_analysis(
        session, user=current_user, analysis_id=analysis_id, ctx=ctx
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
