"""Layer 1: Campaign & Calendar HTTP routes (1 controller call per endpoint)."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.controllers.campaign_controller import CampaignController
from app.controllers.deps import (
    AccessScope,
    Permission,
    RequestContext,
    get_campaign_controller,
    get_current_user,
    get_request_context,
    require,
)
from app.models.user import User
from app.schemas.calendar import CalendarEventsResponse, SchedulePatchRequest
from app.schemas.campaign import (
    CampaignCreateRequest,
    CampaignOut,
    CampaignStatusLiteral,
    CampaignUpdateRequest,
    PaginatedCampaigns,
)

workspace_campaigns_router = APIRouter(prefix="/workspaces/{ws_id}/campaigns", tags=["campaigns"])
calendar_router = APIRouter(prefix="/calendar", tags=["calendar"])
campaign_schedule_router = APIRouter(prefix="/campaigns", tags=["calendar"])

CurrentUserDep = Annotated[User, Depends(get_current_user)]
CampaignCtrlDep = Annotated[CampaignController, Depends(get_campaign_controller)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]


@workspace_campaigns_router.get("", response_model=PaginatedCampaigns)
async def list_campaigns(
    controller: CampaignCtrlDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.CAMPAIGN_READ, workspace_id_param="ws_id")),
    ],
    status_filter: Annotated[CampaignStatusLiteral | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedCampaigns:
    """List campaigns inside workspace filtered by caller RBAC role."""
    return await controller.list_campaigns(
        scope=scope,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )


@workspace_campaigns_router.post(
    "",
    response_model=CampaignOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_campaign(
    payload: CampaignCreateRequest,
    current_user: CurrentUserDep,
    controller: CampaignCtrlDep,
    ctx: RequestCtxDep,
    response: Response,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.CAMPAIGN_MANAGE, workspace_id_param="ws_id")),
    ],
) -> CampaignOut:
    """Create a campaign inside workspace (Reviewer / Owner only)."""
    return await controller.create_campaign(
        scope=scope,
        actor=current_user,
        payload=payload,
        ctx=ctx,
        response=response,
    )


@workspace_campaigns_router.get("/{cid}", response_model=CampaignOut)
async def get_campaign(
    cid: uuid.UUID,
    controller: CampaignCtrlDep,
    response: Response,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.CAMPAIGN_READ, workspace_id_param="ws_id")),
    ],
) -> CampaignOut:
    """Fetch single campaign detail with ETag header."""
    return await controller.get_campaign(scope=scope, campaign_id=cid, response=response)


@workspace_campaigns_router.patch("/{cid}", response_model=CampaignOut)
async def update_campaign(
    cid: uuid.UUID,
    payload: CampaignUpdateRequest,
    current_user: CurrentUserDep,
    controller: CampaignCtrlDep,
    ctx: RequestCtxDep,
    response: Response,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.CAMPAIGN_MANAGE, workspace_id_param="ws_id")),
    ],
) -> CampaignOut:
    """Update campaign details, status transitions, or file policy (Reviewer / Owner only)."""
    return await controller.update_campaign(
        scope=scope,
        actor=current_user,
        campaign_id=cid,
        payload=payload,
        ctx=ctx,
        response=response,
    )


@campaign_schedule_router.patch("/{cid}/schedule", response_model=CampaignOut)
async def patch_campaign_schedule(
    cid: uuid.UUID,
    payload: SchedulePatchRequest,
    current_user: CurrentUserDep,
    controller: CampaignCtrlDep,
    ctx: RequestCtxDep,
    response: Response,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.CAMPAIGN_MANAGE, campaign_id_param="cid")),
    ],
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> CampaignOut:
    """Optimistically update campaign schedule under ETag `If-Match` lock."""
    return await controller.patch_schedule(
        scope=scope,
        actor=current_user,
        campaign_id=cid,
        if_match=if_match,
        payload=payload,
        ctx=ctx,
        response=response,
    )


@calendar_router.get("/events", response_model=CalendarEventsResponse)
async def list_calendar_events(
    controller: CampaignCtrlDep,
    scope: Annotated[AccessScope, Depends(require(Permission.CALENDAR_READ))],
    start: Annotated[datetime | None, Query()] = None,
    end: Annotated[datetime | None, Query()] = None,
    workspace_id: Annotated[uuid.UUID | None, Query()] = None,
    timezone: Annotated[str, Query(min_length=1, max_length=64)] = "Asia/Ho_Chi_Minh",
) -> CalendarEventsResponse:
    """Query calendar events visible across caller workspaces (bounded <= 93 days)."""
    return await controller.list_calendar_events(
        scope=scope,
        start_at=start,
        end_at=end,
        workspace_id=workspace_id,
        timezone_name=timezone,
    )


@calendar_router.get("/export.ics")
async def export_calendar_ics(
    controller: CampaignCtrlDep,
    scope: Annotated[AccessScope, Depends(require(Permission.CALENDAR_READ))],
    start: Annotated[datetime | None, Query()] = None,
    end: Annotated[datetime | None, Query()] = None,
    workspace_id: Annotated[uuid.UUID | None, Query()] = None,
    timezone: Annotated[str, Query(min_length=1, max_length=64)] = "Asia/Ho_Chi_Minh",
) -> Response:
    """Export visible campaign schedule events as RFC 5545 `.ics` calendar."""
    return await controller.export_calendar_ics(
        scope=scope,
        start_at=start,
        end_at=end,
        workspace_id=workspace_id,
        timezone_name=timezone,
    )
