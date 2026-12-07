"""Layer 2: Controller for Jobs listing, cancel, retry & manual document scan."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.user import User
from app.schemas.job import (
    JobActionResponse,
    JobOut,
    JobStatusLiteral,
    ManualScanTriggerOut,
    PaginatedJobs,
)
from app.services.auth import RequestContext
from app.services.jobs import JobService


class JobController:
    """Manage job transaction boundaries, RBAC scope, and post-commit arq dispatch."""

    def __init__(self, *, session: AsyncSession, service: JobService) -> None:
        self._session = session
        self._service = service

    async def list_jobs(
        self,
        *,
        scope: AccessScope,
        ids: list[uuid.UUID] | None,
        status_filter: JobStatusLiteral | None,
        workspace_id: uuid.UUID | None,
        limit: int,
        offset: int,
    ) -> PaginatedJobs:
        """Return paginated jobs visible to caller."""
        return await self._service.list_jobs(
            self._session,
            scope=scope,
            ids=ids,
            status_filter=status_filter,
            workspace_id=workspace_id,
            limit=limit,
            offset=offset,
        )

    async def get_job(self, *, scope: AccessScope, job_id: uuid.UUID) -> JobOut:
        """Fetch single job detail respecting workspace/ownership visibility."""
        return await self._service.get_job(self._session, scope=scope, job_id=job_id)

    async def cancel_job(
        self, *, scope: AccessScope, actor: User, job_id: uuid.UUID, ctx: RequestContext
    ) -> JobActionResponse:
        """Cancel queued job or flag running job, commit, and publish SSE update."""
        try:
            out, recipients = await self._service.cancel_job(
                self._session, scope=scope, actor=actor, job_id=job_id, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        await self._service.publish_job_snapshot(out.job, recipient_ids=recipients)
        return out

    async def retry_job(
        self, *, scope: AccessScope, actor: User, job_id: uuid.UUID, ctx: RequestContext
    ) -> JobActionResponse:
        """Re-queue failed/cancelled job, commit DB, then push arq + SSE."""
        try:
            out, ticket = await self._service.retry_job(
                self._session, scope=scope, actor=actor, job_id=job_id, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        await self._service.dispatch_ticket(ticket)
        return out

    async def trigger_manual_scan(
        self,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        ctx: RequestContext,
    ) -> ManualScanTriggerOut:
        """Trigger manual document version scan job, commit, then dispatch to worker."""
        try:
            out, ticket = await self._service.trigger_manual_scan(
                self._session, scope=scope, actor=actor, document_id=document_id, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        await self._service.dispatch_ticket(ticket)
        return out
