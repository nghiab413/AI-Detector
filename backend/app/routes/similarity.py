"""Similarity & Workspace Reference Library HTTP routes (Layer 1)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Response, status

from app.controllers.deps import (
    AccessScope,
    Permission,
    RequestContext,
    get_current_user,
    get_reference_controller,
    get_request_context,
    get_similarity_controller,
    require,
)
from app.controllers.similarity_controller import ReferenceController, SimilarityController
from app.models.user import User
from app.schemas.analysis import RerunAnalysisRequest
from app.schemas.similarity import (
    CitationDecisionOut,
    CitationDecisionRequest,
    PaginatedReferencesOut,
    ReferenceDocumentOut,
    ReferenceStatusLiteral,
    ReferenceUploadCompleteRequest,
    ReferenceUploadInitOut,
    ReferenceUploadInitRequest,
    SimilarityRerunOut,
    SimilarityResultOut,
    SimilaritySourcePreviewOut,
)

similarity_router = APIRouter(tags=["similarity"])
references_router = APIRouter(tags=["references"])

CurrentUserDep = Annotated[User, Depends(get_current_user)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]
SimilarityControllerDep = Annotated[SimilarityController, Depends(get_similarity_controller)]
ReferenceControllerDep = Annotated[ReferenceController, Depends(get_reference_controller)]


@similarity_router.get(
    "/documents/{doc_id}/versions/{vid}/similarity",
    response_model=SimilarityResultOut,
    dependencies=[Depends(require(Permission.SIMILARITY_READ))],
)
async def get_version_similarity(
    doc_id: uuid.UUID,
    vid: uuid.UUID,
    current_user: CurrentUserDep,
    controller: SimilarityControllerDep,
    ctx: RequestCtxDep,
    run_no: Annotated[int | None, Query(ge=1)] = None,
) -> SimilarityResultOut:
    """Return similarity score, matches & spans (anonymized per RBAC & opt-in rules)."""
    return await controller.get_version_similarity(
        user=current_user,
        document_id=doc_id,
        version_id=vid,
        run_no=run_no,
        ctx=ctx,
    )


@similarity_router.post(
    "/documents/{doc_id}/versions/{vid}/similarity/rerun",
    response_model=SimilarityRerunOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require(Permission.SIMILARITY_RERUN))],
)
async def rerun_version_similarity(
    doc_id: uuid.UUID,
    vid: uuid.UUID,
    current_user: CurrentUserDep,
    controller: SimilarityControllerDep,
    ctx: RequestCtxDep,
    payload: Annotated[RerunAnalysisRequest | None, Body()] = None,
) -> SimilarityRerunOut:
    """Enqueue a non-overwriting similarity rerun (`run_no + 1`) on `arq:analysis`."""
    return await controller.rerun_version_similarity(
        user=current_user,
        document_id=doc_id,
        version_id=vid,
        payload=payload,
        ctx=ctx,
    )


@similarity_router.patch(
    "/documents/{doc_id}/versions/{vid}/similarity/matches/{match_id}/citation",
    response_model=CitationDecisionOut,
    dependencies=[Depends(require(Permission.REVIEW_DECIDE, document_id_param="doc_id"))],
)
async def update_citation_decision(
    doc_id: uuid.UUID,
    vid: uuid.UUID,
    match_id: uuid.UUID,
    payload: CitationDecisionRequest,
    current_user: CurrentUserDep,
    controller: SimilarityControllerDep,
    ctx: RequestCtxDep,
) -> CitationDecisionOut:
    """Reviewer toggles accepted valid citation and updates effective similarity score."""
    return await controller.update_citation_decision(
        user=current_user,
        document_id=doc_id,
        version_id=vid,
        match_id=match_id,
        payload=payload,
        ctx=ctx,
    )


@similarity_router.get(
    "/documents/{doc_id}/versions/{vid}/similarity/matches/{match_id}/source-preview",
    response_model=SimilaritySourcePreviewOut,
    dependencies=[Depends(require(Permission.SIMILARITY_READ))],
)
async def get_match_source_preview(
    doc_id: uuid.UUID,
    vid: uuid.UUID,
    match_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: SimilarityControllerDep,
    ctx: RequestCtxDep,
) -> SimilaritySourcePreviewOut:
    """Return unmasked side-by-side texts exclusively to workspace Reviewers/Admin."""
    return await controller.get_match_source_preview(
        user=current_user,
        document_id=doc_id,
        version_id=vid,
        match_id=match_id,
        ctx=ctx,
    )


@references_router.get(
    "/workspaces/{ws_id}/references",
    response_model=PaginatedReferencesOut,
)
async def list_workspace_references(
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.REFERENCE_READ, workspace_id_param="ws_id")),
    ],
    controller: ReferenceControllerDep,
    q: Annotated[str | None, Query(max_length=120)] = None,
    ref_status: Annotated[ReferenceStatusLiteral | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedReferencesOut:
    """List workspace Reference Library items (Reviewer/Owner/Admin only)."""
    return await controller.list_references(
        scope=scope,
        search_query=q,
        status_filter=ref_status,
        limit=limit,
        offset=offset,
    )


@references_router.post(
    "/workspaces/{ws_id}/references/upload-init",
    response_model=ReferenceUploadInitOut,
    status_code=status.HTTP_201_CREATED,
)
async def init_reference_upload(
    payload: ReferenceUploadInitRequest,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.REFERENCE_MANAGE, workspace_id_param="ws_id")),
    ],
    current_user: CurrentUserDep,
    controller: ReferenceControllerDep,
    ctx: RequestCtxDep,
) -> ReferenceUploadInitOut:
    """Allocate presigned PUT URL for uploading a reference source file."""
    return await controller.init_reference_upload(
        scope=scope,
        actor=current_user,
        payload=payload,
        ctx=ctx,
    )


@references_router.post(
    "/workspaces/{ws_id}/references/{ref_id}/complete",
    response_model=ReferenceDocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def complete_reference_upload(
    ref_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.REFERENCE_MANAGE, workspace_id_param="ws_id")),
    ],
    current_user: CurrentUserDep,
    controller: ReferenceControllerDep,
    ctx: RequestCtxDep,
    payload: Annotated[ReferenceUploadCompleteRequest | None, Body()] = None,
) -> ReferenceDocumentOut:
    """Confirm reference upload in RustFS and trigger indexing worker."""
    return await controller.complete_reference_upload(
        scope=scope,
        actor=current_user,
        reference_id=ref_id,
        payload=payload,
        ctx=ctx,
    )


@references_router.delete(
    "/workspaces/{ws_id}/references/{ref_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_reference(
    ref_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.REFERENCE_MANAGE, workspace_id_param="ws_id")),
    ],
    current_user: CurrentUserDep,
    controller: ReferenceControllerDep,
    ctx: RequestCtxDep,
) -> Response:
    """Delete a workspace Reference Library item along with its indexed fingerprints."""
    return await controller.delete_reference(
        scope=scope,
        actor=current_user,
        reference_id=ref_id,
        ctx=ctx,
    )
