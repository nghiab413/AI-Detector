"""Analysis, Revision Advisor, Re-run & Version Compare HTTP routes (Layer 1)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Response, status

from app.controllers.analysis_controller import AnalysisController
from app.controllers.deps import (
    AccessScope,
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

analyses_router = APIRouter(prefix="/analyses", tags=["analyses"])
v2_analyses_router = APIRouter(tags=["analyses"])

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
    ctx: RequestCtxDep,
) -> AnalysisResult:
    """Return full analysis result with role-filtered EXIF tree & short-lived ELA URLs."""
    return await controller.get_analysis(user=current_user, analysis_id=analysis_id, ctx=ctx)


@analyses_router.post(
    "/{analysis_id}/rerun",
    response_model=RerunAnalysisOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require(Permission.ANALYSIS_RERUN))],
)
async def rerun_by_analysis_id(
    analysis_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: AnalysisControllerDep,
    ctx: RequestCtxDep,
    payload: Annotated[RerunAnalysisRequest | None, Body()] = None,
) -> RerunAnalysisOut:
    """Trigger a non-overwriting `run_no + 1` AI scan from an existing analysis ID."""
    return await controller.rerun_by_analysis_id(
        user=current_user, analysis_id=analysis_id, payload=payload, ctx=ctx
    )


@analyses_router.get(
    "/{analysis_id}/revision-suggestions",
    response_model=RevisionSuggestionListOut,
    dependencies=[Depends(require(Permission.ANALYSIS_READ))],
)
async def list_revision_suggestions(
    analysis_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: AnalysisControllerDep,
    ctx: RequestCtxDep,
) -> RevisionSuggestionListOut:
    """Return ethical originality & transparency advisories for an accessible analysis."""
    return await controller.list_revision_suggestions(
        user=current_user, analysis_id=analysis_id, ctx=ctx
    )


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
    """Delete an owned analysis and its derived storage artifacts (audit logged)."""
    return await controller.delete_analysis(user=current_user, analysis_id=analysis_id, ctx=ctx)


@v2_analyses_router.get(
    "/documents/{doc_id}/versions/{vid}/analyses",
    response_model=VersionAnalysisHistoryOut,
    dependencies=[Depends(require(Permission.ANALYSIS_READ))],
)
async def list_version_analyses(
    doc_id: uuid.UUID,
    vid: uuid.UUID,
    current_user: CurrentUserDep,
    controller: AnalysisControllerDep,
    ctx: RequestCtxDep,
) -> VersionAnalysisHistoryOut:
    """Return ordered AI analysis runs (`run_no` desc) for a DocumentVersion."""
    return await controller.list_version_analyses(
        user=current_user, document_id=doc_id, version_id=vid, ctx=ctx
    )


@v2_analyses_router.post(
    "/documents/{doc_id}/versions/{vid}/analyses/rerun",
    response_model=RerunAnalysisOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require(Permission.ANALYSIS_RERUN))],
)
async def rerun_version_analysis(
    doc_id: uuid.UUID,
    vid: uuid.UUID,
    current_user: CurrentUserDep,
    controller: AnalysisControllerDep,
    ctx: RequestCtxDep,
    payload: Annotated[RerunAnalysisRequest | None, Body()] = None,
) -> RerunAnalysisOut:
    """Create new `run_no + 1` AI analysis & enqueue onto `analysis` worker queue."""
    return await controller.rerun_version_analysis(
        user=current_user, document_id=doc_id, version_id=vid, payload=payload, ctx=ctx
    )


@v2_analyses_router.get(
    "/documents/{doc_id}/compare",
    response_model=DocumentCompareOut,
    dependencies=[Depends(require(Permission.ANALYSIS_READ))],
)
async def compare_document_versions(
    doc_id: uuid.UUID,
    v1: Annotated[uuid.UUID, Query()],
    v2: Annotated[uuid.UUID, Query()],
    current_user: CurrentUserDep,
    controller: AnalysisControllerDep,
    ctx: RequestCtxDep,
) -> DocumentCompareOut:
    """Compare AI probabilities, signals & line diffs across two versions of a document."""
    return await controller.compare_document_versions(
        user=current_user, document_id=doc_id, v1_id=v1, v2_id=v2, ctx=ctx
    )


@v2_analyses_router.post(
    "/workspaces/{ws_id}/campaigns/{cid}/analyses/rerun",
    response_model=CampaignBatchRerunOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def rerun_campaign_analyses(
    cid: uuid.UUID,
    current_user: CurrentUserDep,
    controller: AnalysisControllerDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.CAMPAIGN_MANAGE, workspace_id_param="ws_id")),
    ],
    payload: Annotated[RerunAnalysisRequest | None, Body()] = None,
) -> CampaignBatchRerunOut:
    """Batch re-run validated non-final submissions in a campaign (reviewer-only, throttled)."""
    return await controller.rerun_campaign_analyses(
        scope=scope, user=current_user, campaign_id=cid, payload=payload, ctx=ctx
    )
