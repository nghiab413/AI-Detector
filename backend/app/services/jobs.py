"""Layer 3: Job state machine, idempotent arq dispatch portal, backoff & recovery."""

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import cast

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.policy import AccessScope
from app.models.job import Job
from app.models.user import User
from app.repositories.document_repository import DocumentRepository
from app.repositories.job_repository import JobRepository
from app.repositories.notification_repository import NotificationRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.job import (
    JobActionResponse,
    JobOut,
    JobQueueLiteral,
    JobStatusLiteral,
    ManualScanTriggerOut,
    PaginatedJobs,
)
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.queue import JobQueueService
from app.services.realtime import RealtimePublisher

_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelled"}),
    "running": frozenset({"completed", "failed", "cancelled"}),
    "failed": frozenset({"queued"}),
    "cancelled": frozenset({"queued"}),
    "completed": frozenset(),
}

_JOB_ARQ_FN_MAP: dict[str, str] = {
    "validate": "validate_document_version_job",
    "scan": "scan_document_version_job",
    "rescan": "scan_document_version_job",
    "purge": "run_trash_purge_job",
    "digest": "run_notification_digest_job",
}

_SECRET_PATTERN = re.compile(
    r"(bearer\s+[A-Za-z0-9._-]+|sk-[A-Za-z0-9_-]{8,}|password\s*=\s*\S+)",
    re.IGNORECASE,
)


def is_valid_job_transition(current_status: str, next_status: str) -> bool:
    """Validate allowed Phase 8 job state machine transitions."""
    if current_status == next_status:
        return True
    allowed = _ALLOWED_TRANSITIONS.get(current_status, frozenset())
    return next_status in allowed


def compute_backoff_seconds(
    attempts: int, *, base_seconds: int = 30, max_seconds: int = 3600
) -> int:
    """Compute bounded exponential retry delay (`base * 2**(attempts - 1)`)."""
    exp = max(0, attempts - 1)
    delay = base_seconds * (2**exp)
    return int(min(max_seconds, delay))


def sanitize_job_error_message(raw: str | None) -> str | None:
    """Redact potential tokens/tracebacks and cap user-facing error text to 240 chars."""
    if not raw:
        return None
    single_line = " ".join(raw.splitlines()).strip()
    redacted = _SECRET_PATTERN.sub("[REDACTED]", single_line)
    return redacted[:240]


def _sanitize_payload(raw: dict[str, object] | None) -> dict[str, object]:
    if not raw:
        return {}
    blocked = {"password", "token", "secret", "api_key", "object_key"}
    return {k: v for k, v in raw.items() if k.lower() not in blocked}


def _to_job_out(job: Job) -> JobOut:
    queue_val = cast(JobQueueLiteral, job.queue_name)
    status_val = cast(JobStatusLiteral, job.status)
    return JobOut(
        id=job.id,
        queue_name=queue_val,
        job_type=job.job_type,
        workspace_id=job.workspace_id,
        created_by=job.created_by,
        resource_type=job.resource_type,
        resource_id=job.resource_id,
        status=status_val,
        progress=job.progress,
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        dead_lettered=job.dead_lettered,
        cancel_requested=job.cancel_requested,
        error_code=job.error_code,
        error_message=job.error_message,
        payload_json=dict(job.payload_json or {}),
        result_json=dict(job.result_json) if job.result_json is not None else None,
        next_retry_at=job.next_retry_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def job_event_payload(job: Job) -> dict[str, object]:
    """Serialize sanitized job SSE event payload without secrets or raw storage keys."""
    return _to_job_out(job).model_dump(mode="json")


@dataclass(frozen=True, slots=True)
class StagedDispatch:
    """Post-commit dispatch ticket pushed onto arq and SSE once DB commit succeeds."""

    job: JobOut
    arq_func: str
    args: tuple[object, ...]
    queue_name: JobQueueLiteral
    defer_by_seconds: int = 0
    notify_user_ids: tuple[uuid.UUID, ...] = ()


class JobService:
    """Single authoritative entry point for staging, dispatching, cancelling & retrying jobs."""

    def __init__(
        self,
        *,
        settings: Settings,
        queue: JobQueueService | None,
        redis: Redis | None,
        audit: AuditService,
        realtime: RealtimePublisher | None = None,
    ) -> None:
        self._settings = settings
        self._queue = queue
        self._redis = redis
        self._audit = audit
        self._realtime = realtime or (
            RealtimePublisher(redis, settings) if redis is not None else None
        )
        self._repo = JobRepository()
        self._notifs = NotificationRepository()
        self._docs = DocumentRepository()

    async def stage_job(
        self,
        session: AsyncSession,
        *,
        queue_name: JobQueueLiteral,
        job_type: str,
        workspace_id: uuid.UUID | None,
        created_by: uuid.UUID,
        resource_type: str,
        resource_id: uuid.UUID | None,
        arq_func: str | None = None,
        args: tuple[object, ...] | None = None,
        idempotency_key: str | None = None,
        payload_json: dict[str, object] | None = None,
        max_attempts: int = 3,
        defer_by_seconds: int = 0,
    ) -> tuple[JobOut, StagedDispatch | None]:
        """Stage a Job row inside current transaction, deduplicating by `idempotency_key`."""
        if idempotency_key is not None:
            existing = await self._repo.get_active_by_idempotency(
                session, idempotency_key=idempotency_key
            )
            if existing is not None:
                return _to_job_out(existing), None

        job = Job(
            queue_name=queue_name,
            job_type=job_type,
            workspace_id=workspace_id,
            created_by=created_by,
            resource_type=resource_type,
            resource_id=resource_id,
            status="queued",
            progress=0,
            attempts=0,
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
            payload_json=_sanitize_payload(payload_json),
        )
        job = await self._repo.add(session, job)
        out = _to_job_out(job)
        fn_name = arq_func or _JOB_ARQ_FN_MAP.get(job_type, job_type)
        resolved_args = (
            args
            if args is not None
            else ((str(resource_id), str(job.id)) if resource_id is not None else (str(job.id),))
        )

        recipients: list[uuid.UUID] = [created_by]
        if workspace_id is not None:
            rev_ids = await self._notifs.list_workspace_reviewer_ids_system(
                session, workspace_id=workspace_id
            )
            recipients.extend(rev_ids)

        ticket = StagedDispatch(
            job=out,
            arq_func=fn_name,
            args=resolved_args,
            queue_name=queue_name,
            defer_by_seconds=defer_by_seconds,
            notify_user_ids=tuple(dict.fromkeys(recipients)),
        )
        return out, ticket

    async def enqueue(
        self,
        session: AsyncSession,
        *,
        queue_name: JobQueueLiteral,
        job_type: str,
        workspace_id: uuid.UUID | None,
        created_by: uuid.UUID,
        resource_type: str,
        resource_id: uuid.UUID | None,
        arq_func: str | None = None,
        args: tuple[object, ...] | None = None,
        idempotency_key: str | None = None,
        payload_json: dict[str, object] | None = None,
        max_attempts: int = 3,
        defer_by_seconds: int = 0,
    ) -> tuple[JobOut, StagedDispatch | None]:
        """Unified portal alias (`stage_job` + post-commit dispatch ticket)."""
        return await self.stage_job(
            session,
            queue_name=queue_name,
            job_type=job_type,
            workspace_id=workspace_id,
            created_by=created_by,
            resource_type=resource_type,
            resource_id=resource_id,
            arq_func=arq_func,
            args=args,
            idempotency_key=idempotency_key,
            payload_json=payload_json,
            max_attempts=max_attempts,
            defer_by_seconds=defer_by_seconds,
        )

    async def dispatch_ticket(self, ticket: StagedDispatch | None) -> None:
        """Push staged job to arq and publish initial SSE `job.updated` after DB commit."""
        if ticket is None:
            return
        if self._queue is not None:
            if ticket.defer_by_seconds > 0 and hasattr(self._queue, "enqueue_delayed"):
                await self._queue.enqueue_delayed(
                    ticket.arq_func,
                    *ticket.args,
                    defer_by_seconds=ticket.defer_by_seconds,
                    queue=ticket.queue_name,
                    job_id=f"job:{ticket.job.id}",
                )
            else:
                await self._queue.enqueue(
                    ticket.arq_func,
                    *ticket.args,
                    queue=ticket.queue_name,
                    job_id=f"job:{ticket.job.id}",
                )
        if self._realtime is not None:
            await self._realtime.publish_to_users(
                ticket.notify_user_ids or (ticket.job.created_by,),
                event_type="job.updated",
                data=ticket.job.model_dump(mode="json"),
            )

    async def list_jobs(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        ids: list[uuid.UUID] | None = None,
        status_filter: JobStatusLiteral | None = None,
        workspace_id: uuid.UUID | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedJobs:
        """List jobs visible to caller (own jobs + workspaces where caller is Reviewer)."""
        reviewer_ws_ids = await self._repo.list_reviewer_workspace_ids(
            session, user_id=scope.actor_id
        )
        rows, total = await self._repo.list_visible_jobs(
            session,
            scope=scope,
            reviewer_workspace_ids=reviewer_ws_ids,
            ids=ids,
            status_filter=status_filter,
            workspace_id=workspace_id,
            limit=limit,
            offset=offset,
        )
        return PaginatedJobs(
            items=[_to_job_out(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_job(
        self, session: AsyncSession, *, scope: AccessScope, job_id: uuid.UUID
    ) -> JobOut:
        """Fetch single job enforcing anti-IDOR visibility."""
        reviewer_ws_ids = await self._repo.list_reviewer_workspace_ids(
            session, user_id=scope.actor_id
        )
        job = await self._repo.get_visible_job(
            session,
            scope=scope,
            job_id=job_id,
            reviewer_workspace_ids=reviewer_ws_ids,
        )
        if job is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tác vụ yêu cầu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        return _to_job_out(job)

    async def cancel_job(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        job_id: uuid.UUID,
        ctx: RequestContext,
    ) -> tuple[JobActionResponse, tuple[uuid.UUID, ...]]:
        """Cancel queued job immediately or flag running job for checkpoint cancellation."""
        reviewer_ws_ids = await self._repo.list_reviewer_workspace_ids(
            session, user_id=scope.actor_id
        )
        job = await self._repo.get_visible_job(
            session,
            scope=scope,
            job_id=job_id,
            reviewer_workspace_ids=reviewer_ws_ids,
            for_update=True,
        )
        if job is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tác vụ yêu cầu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if job.status in ("completed", "failed", "cancelled"):
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="JOB_NOT_CANCELLABLE",
                message="Không thể hủy tác vụ đã kết thúc.",
                message_key="JOB_NOT_CANCELLABLE",
            )

        now = datetime.now(UTC)
        job.cancel_requested = True
        if job.status == "queued":
            job.status = "cancelled"
            job.finished_at = now
            msg = "Đã hủy tác vụ trong hàng đợi."
        else:
            if self._redis is not None:
                await self._redis.set(f"job:cancel:{job.id}", "1", ex=300)
            msg = "Đã gửi yêu cầu dừng tác vụ đang chạy."

        await session.flush()
        await session.refresh(job)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="job.cancel_requested",
                resource_type="job",
                resource_id=job.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"status": job.status},
            ),
        )
        out = _to_job_out(job)
        return JobActionResponse(job=out, message=msg), (actor.id, job.created_by)

    async def retry_job(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        job_id: uuid.UUID,
        ctx: RequestContext,
    ) -> tuple[JobActionResponse, StagedDispatch]:
        """Re-enqueue a failed or cancelled job safely using its active idempotency guard."""
        reviewer_ws_ids = await self._repo.list_reviewer_workspace_ids(
            session, user_id=scope.actor_id
        )
        job = await self._repo.get_visible_job(
            session,
            scope=scope,
            job_id=job_id,
            reviewer_workspace_ids=reviewer_ws_ids,
            for_update=True,
        )
        if job is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tác vụ yêu cầu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if job.status not in ("failed", "cancelled"):
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="JOB_NOT_RETRYABLE",
                message="Chỉ có thể thử lại tác vụ thất bại hoặc đã hủy.",
                message_key="JOB_NOT_RETRYABLE",
            )
        if job.idempotency_key is not None:
            active = await self._repo.get_active_by_idempotency(
                session, idempotency_key=job.idempotency_key
            )
            if active is not None and active.id != job.id:
                raise AppError(
                    status_code=HTTPStatus.CONFLICT,
                    code="JOB_ALREADY_ACTIVE",
                    message="Tác vụ tương ứng đang chạy.",
                    message_key="JOB_ALREADY_ACTIVE",
                )

        job.status = "queued"
        job.progress = 0
        job.attempts = 0
        job.dead_lettered = False
        job.cancel_requested = False
        job.error_code = None
        job.error_message = None
        job.next_retry_at = None
        job.started_at = None
        job.finished_at = None
        await session.flush()
        await session.refresh(job)

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="job.retried",
                resource_type="job",
                resource_id=job.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
            ),
        )
        out = _to_job_out(job)
        fn_name = _JOB_ARQ_FN_MAP.get(job.job_type, job.job_type)
        args: tuple[object, ...] = (
            (str(job.resource_id), str(job.id)) if job.resource_id is not None else (str(job.id),)
        )
        ticket = StagedDispatch(
            job=out,
            arq_func=fn_name,
            args=args,
            queue_name=out.queue_name,
            notify_user_ids=(actor.id, job.created_by),
        )
        return JobActionResponse(job=out, message="Đã đưa tác vụ vào hàng đợi chạy lại."), ticket

    async def trigger_manual_scan(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        document_id: uuid.UUID,
        ctx: RequestContext,
    ) -> tuple[ManualScanTriggerOut, StagedDispatch | None]:
        """Trigger a manual `scan` job on a validated non-final document."""
        doc = await self._docs.get_document_scoped(
            session, scope=scope, document_id=document_id, for_update=True
        )
        if doc is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if doc.is_final or doc.current_version_id is None:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="SCAN_CAMPAIGN_POLICY_BLOCKED",
                message="Tài liệu chưa sẵn sàng hoặc đã bị khóa.",
                message_key="SCAN_CAMPAIGN_POLICY_BLOCKED",
            )

        ver_pair = await self._docs.get_version_scoped(
            session,
            scope=scope,
            document_id=document_id,
            version_id=doc.current_version_id,
        )
        ver = ver_pair[1] if ver_pair is not None else None
        if ver is None or ver.upload_status != "validated":
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="SCAN_CAMPAIGN_POLICY_BLOCKED",
                message="Phiên bản tài liệu chưa hoàn tất kiểm chứng.",
                message_key="SCAN_CAMPAIGN_POLICY_BLOCKED",
            )

        doc.submission_status = "scanning"
        job_out, ticket = await self.stage_job(
            session,
            queue_name="analysis",
            job_type="scan",
            workspace_id=doc.workspace_id,
            created_by=actor.id,
            resource_type="document_version",
            resource_id=ver.id,
            arq_func="scan_document_version_job",
            args=(str(ver.id),),
            idempotency_key=f"scan:{ver.id}",
            payload_json={
                "document_id": str(doc.id),
                "version_id": str(ver.id),
                "title": doc.title,
                "manual": True,
            },
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="document.manual_scan_triggered",
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"job_id": str(job_out.id), "version_id": str(ver.id)},
            ),
        )
        return ManualScanTriggerOut(job=job_out, document_id=doc.id, version_id=ver.id), ticket

    async def publish_job_snapshot(
        self, job: JobOut, *, recipient_ids: tuple[uuid.UUID, ...]
    ) -> None:
        """Emit `job.updated` SSE notification safely after commit."""
        if self._realtime is None:
            return
        await self._realtime.publish_to_users(
            recipient_ids,
            event_type="job.updated",
            data=job.model_dump(mode="json"),
        )

    async def recover_stale_jobs(
        self, session: AsyncSession, *, now: datetime | None = None
    ) -> tuple[list[StagedDispatch], int]:
        """Recover stuck `running` jobs past stale timeout via retry or dead-letter."""
        cutoff_base = now or datetime.now(UTC)
        stale_before = cutoff_base - timedelta(seconds=self._settings.job_stale_timeout_seconds)
        stale_rows = await self._repo.list_stale_running_system(session, stale_before=stale_before)
        tickets: list[StagedDispatch] = []
        dead_count = 0
        for job in stale_rows:
            if job.attempts < job.max_attempts:
                job.status = "queued"
                job.progress = 0
                job.next_retry_at = cutoff_base + timedelta(
                    seconds=compute_backoff_seconds(
                        job.attempts + 1, base_seconds=self._settings.job_retry_base_seconds
                    )
                )
                job.error_code = "WORKER_STALE_RECOVERED"
                job.error_message = sanitize_job_error_message(
                    "Worker stalled mid-job; re-queued cleanly."
                )
                await session.flush()
                await session.refresh(job)
                out = _to_job_out(job)
                fn_name = _JOB_ARQ_FN_MAP.get(job.job_type, job.job_type)
                args: tuple[object, ...] = (
                    (str(job.resource_id), str(job.id))
                    if job.resource_id is not None
                    else (str(job.id),)
                )
                tickets.append(
                    StagedDispatch(
                        job=out,
                        arq_func=fn_name,
                        args=args,
                        queue_name=out.queue_name,
                        notify_user_ids=(job.created_by,),
                    )
                )
            else:
                job.status = "failed"
                job.dead_lettered = True
                job.finished_at = cutoff_base
                job.error_code = "WORKER_TIMEOUT"
                job.error_message = sanitize_job_error_message(
                    "Background worker exceeded maximum attempts."
                )
                dead_count += 1
        return tickets, dead_count
