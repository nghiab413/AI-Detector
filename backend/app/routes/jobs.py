"""Layer 1: Jobs tracking, cancel/retry, and manual document scan routes."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.controllers.deps import (
    AccessScope,
    Permission,
    RequestContext,
    get_current_user,
    get_job_controller,
    get_request_context,
    require,
)
from app.controllers.job_controller import JobController
from app.models.user import User
from app.schemas.job import (
    JobActionResponse,
    JobOut,
    JobStatusLiteral,
    ManualScanTriggerOut,
    PaginatedJobs,
)

jobs_router = APIRouter(prefix="/jobs", tags=["jobs"])
ws_scan_router = APIRouter(prefix="/workspaces/{ws_id}", tags=["jobs"])

CurrentUserDep = Annotated[User, Depends(get_current_user)]
JobCtrlDep = Annotated[JobController, Depends(get_job_controller)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]


@jobs_router.get("", response_model=PaginatedJobs)
async def list_jobs(
    controller: JobCtrlDep,
    scope: Annotated[AccessScope, Depends(require(Permission.JOB_READ))],
    ids: Annotated[list[uuid.UUID] | None, Query()] = None,
    status_filter: Annotated[JobStatusLiteral | None, Query(alias="status")] = None,
    workspace_id: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedJobs:
    """List background jobs scoped by creator ownership or Reviewer workspace."""
    return await controller.list_jobs(
        scope=scope,
        ids=ids[:50] if ids else None,
        status_filter=status_filter,
        workspace_id=workspace_id,
        limit=limit,
        offset=offset,
    )


@jobs_router.get("/{job_id}", response_model=JobOut)
async def get_job(
    job_id: uuid.UUID,
    controller: JobCtrlDep,
    scope: Annotated[AccessScope, Depends(require(Permission.JOB_READ))],
) -> JobOut:
    """Get progress details for a visible background job (404 anti-IDOR)."""
    return await controller.get_job(scope=scope, job_id=job_id)


@jobs_router.post("/{job_id}/cancel", response_model=JobActionResponse)
async def cancel_job(
    job_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: JobCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[AccessScope, Depends(require(Permission.JOB_CANCEL))],
) -> JobActionResponse:
    """Cancel queued job or signal checkpoint stop for a running job."""
    return await controller.cancel_job(scope=scope, actor=current_user, job_id=job_id, ctx=ctx)


@jobs_router.post("/{job_id}/retry", response_model=JobActionResponse)
async def retry_job(
    job_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: JobCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[AccessScope, Depends(require(Permission.JOB_CANCEL))],
) -> JobActionResponse:
    """Re-enqueue a failed or cancelled job onto its target queue."""
    return await controller.retry_job(scope=scope, actor=current_user, job_id=job_id, ctx=ctx)


@ws_scan_router.post(
    "/documents/{doc_id}/scan",
    response_model=ManualScanTriggerOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_manual_document_scan(
    doc_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: JobCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.ANALYSIS_CREATE, workspace_id_param="ws_id")),
    ],
) -> ManualScanTriggerOut:
    """Manually trigger background `scan` job when campaign `auto_scan` is disabled."""
    return await controller.trigger_manual_scan(
        scope=scope, actor=current_user, document_id=doc_id, ctx=ctx
    )
