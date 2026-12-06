"""Analysis & report HTTP routes (each endpoint invokes one AnalysisController method)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.controllers.analysis_controller import AnalysisController
from app.controllers.deps import (
    Permission,
    RequestContext,
    get_analysis_controller,
    get_current_user,
    get_request_context,
    require,
)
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

analyses_router = APIRouter(prefix="/analyses", tags=["analyses"])

CurrentUserDep = Annotated[User, Depends(get_current_user)]
AnalysisControllerDep = Annotated[AnalysisController, Depends(get_analysis_controller)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]


@analyses_router.post(
    "",
    response_model=AnalysisResult,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require(Permission.ANALYSIS_CREATE))],
)
async def create_analysis(
    payload: CreateAnalysisRequest,
    response: Response,
    current_user: CurrentUserDep,
    controller: AnalysisControllerDep,
) -> AnalysisResult:
    """Enqueue an analysis for an owned ready file (idempotent per file + algorithm_version)."""
    return await controller.create_analysis(user=current_user, payload=payload, response=response)


@analyses_router.get(
    "",
    response_model=PaginatedAnalyses,
    dependencies=[Depends(require(Permission.ANALYSIS_READ))],
)
async def list_analyses(
    current_user: CurrentUserDep,
    controller: AnalysisControllerDep,
    analysis_status: Annotated[AnalysisStatus | None, Query(alias="status")] = None,
    file_category: Annotated[FileCategory | None, Query()] = None,
    sort_by: Annotated[AnalysisSortBy, Query()] = "created_at",
    sort_order: Annotated[SortOrder, Query()] = "desc",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedAnalyses:
    """List analyses owned strictly by the authenticated user."""
    return await controller.list_analyses(
        user=current_user,
        analysis_status=analysis_status,
        file_category=file_category,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )


@analyses_router.get(
    "/{analysis_id}",
    response_model=AnalysisResult,
    dependencies=[Depends(require(Permission.ANALYSIS_READ))],
)
async def get_analysis(
    analysis_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: AnalysisControllerDep,
) -> AnalysisResult:
    """Return full analysis result and fresh short-lived presigned overlay URLs (404 on IDOR)."""
    return await controller.get_analysis(user=current_user, analysis_id=analysis_id)


@analyses_router.delete(
    "/{analysis_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.ANALYSIS_DELETE))],
)
async def delete_analysis(
    analysis_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: AnalysisControllerDep,
    ctx: RequestCtxDep,
) -> Response:
    """Delete an owned analysis, its signals, and derived overlays from RustFS."""
    return await controller.delete_analysis(user=current_user, analysis_id=analysis_id, ctx=ctx)
