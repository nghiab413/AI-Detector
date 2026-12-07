"""Layer 2: Campaign & Calendar controller managing transaction & HTTP boundaries."""

import uuid
from datetime import datetime

from fastapi import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.domain_errors import AppError
from app.core.policy import AccessScope
from app.models.user import User
from app.schemas.calendar import CalendarEventsResponse, SchedulePatchRequest
from app.schemas.campaign import (
    CampaignCreateRequest,
    CampaignOut,
    CampaignStatusLiteral,
    CampaignUpdateRequest,
    PaginatedCampaigns,
)
from app.services.auth import RequestContext
from app.services.campaigns import CampaignService


class CampaignController:
    """Orchestrate CampaignService operations, transactions, ETag headers, & post-commit mail."""

    def __init__(self, *, session: AsyncSession, service: CampaignService) -> None:
        self._session = session
        self._service = service

    async def list_campaigns(
        self,
        *,
        scope: AccessScope,
        status_filter: CampaignStatusLiteral | None,
        limit: int,
        offset: int,
    ) -> PaginatedCampaigns:
        """List campaigns scoped to caller workspace and role visibility."""
        return await self._service.list_campaigns(
            self._session,
            scope=scope,
            status_filter=status_filter,
            limit=limit,
            offset=offset,
        )

    async def create_campaign(
        self,
        *,
        scope: AccessScope,
        actor: User,
        payload: CampaignCreateRequest,
        ctx: RequestContext,
        response: Response,
    ) -> CampaignOut:
        """Create a campaign, commit DB transaction, set ETag header, and notify authors."""
        try:
            out, emails = await self._service.create_campaign(
                self._session,
                scope=scope,
                actor=actor,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        await self._service.dispatch_emails(emails)
        response.headers["ETag"] = out.etag
        return out

    async def get_campaign(
        self,
        *,
        scope: AccessScope,
        campaign_id: uuid.UUID,
        response: Response,
    ) -> CampaignOut:
        """Fetch campaign detail with weak ETag header."""
        out = await self._service.get_campaign(
            self._session,
            scope=scope,
            campaign_id=campaign_id,
        )
        response.headers["ETag"] = out.etag
        return out

    async def update_campaign(
        self,
        *,
        scope: AccessScope,
        actor: User,
        campaign_id: uuid.UUID,
        payload: CampaignUpdateRequest,
        ctx: RequestContext,
        response: Response,
    ) -> CampaignOut:
        """Patch campaign policy, status, or schedule cleanly and commit."""
        try:
            out, emails = await self._service.update_campaign(
                self._session,
                scope=scope,
                actor=actor,
                campaign_id=campaign_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        await self._service.dispatch_emails(emails)
        response.headers["ETag"] = out.etag
        return out

    async def patch_schedule(
        self,
        *,
        scope: AccessScope,
        actor: User,
        campaign_id: uuid.UUID,
        if_match: str | None,
        payload: SchedulePatchRequest,
        ctx: RequestContext,
        response: Response,
    ) -> CampaignOut:
        """Update schedule atomically under ETag optimistic lock, preserving conflict audit."""
        try:
            out, emails = await self._service.patch_schedule(
                self._session,
                scope=scope,
                actor=actor,
                campaign_id=campaign_id,
                if_match=if_match,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
        except AppError as exc:
            if exc.code == "SCHEDULE_CONFLICT":
                await self._session.commit()
            else:
                await self._session.rollback()
            raise
        except Exception:
            await self._session.rollback()
            raise
        await self._service.dispatch_emails(emails)
        response.headers["ETag"] = out.etag
        return out

    async def list_calendar_events(
        self,
        *,
        scope: AccessScope,
        start_at: datetime | None,
        end_at: datetime | None,
        workspace_id: uuid.UUID | None,
        timezone_name: str,
    ) -> CalendarEventsResponse:
        """List calendar events bounded to <= 93 days for caller's workspaces."""
        return await self._service.list_calendar_events(
            self._session,
            scope=scope,
            start_at=start_at,
            end_at=end_at,
            workspace_id_filter=workspace_id,
            timezone_name=timezone_name,
        )

    async def export_calendar_ics(
        self,
        *,
        scope: AccessScope,
        start_at: datetime | None,
        end_at: datetime | None,
        workspace_id: uuid.UUID | None,
        timezone_name: str,
    ) -> Response:
        """Export visible campaign events as a downloadable RFC 5545 `.ics` file."""
        ics_bytes = await self._service.export_calendar_ics(
            self._session,
            scope=scope,
            start_at=start_at,
            end_at=end_at,
            workspace_id_filter=workspace_id,
            timezone_name=timezone_name,
        )
        return Response(
            content=ics_bytes,
            media_type="text/calendar; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="aidetector-campaigns.ics"',
                "Cache-Control": "no-store",
            },
        )
