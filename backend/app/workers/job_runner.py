"""Shared worker state-machine runner & Redis SSE checkpoint helper (Phase 8)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.repositories.job_repository import JobRepository
from app.repositories.notification_repository import NotificationRepository
from app.services.jobs import (
    compute_backoff_seconds,
    job_event_payload,
    sanitize_job_error_message,
)
from app.services.queue import JobQueueService
from app.services.realtime import RealtimePublisher


class JobCancelledError(Exception):
    """Raised internally when a worker detects cancel requested at checkpoint."""


async def _recipients_for_job(
    session: AsyncSession, *, created_by: uuid.UUID, workspace_id: uuid.UUID | None
) -> list[uuid.UUID]:
    ids: list[uuid.UUID] = [created_by]
    if workspace_id is not None:
        rev_ids = await NotificationRepository().list_workspace_reviewer_ids_system(
            session, workspace_id=workspace_id
        )
        ids.extend(rev_ids)
    return list(dict.fromkeys(ids))


async def _publish_job_payload(
    *,
    redis: Redis | None,
    settings: Settings,
    recipients: list[uuid.UUID],
    payload: dict[str, object],
) -> None:
    if redis is None or not recipients:
        return
    await RealtimePublisher(redis, settings).publish_to_users(
        recipients, event_type="job.updated", data=payload
    )


async def is_job_cancel_requested(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    job_id: uuid.UUID,
    redis: Redis | None = None,
) -> bool:
    """Check both fast Redis cancel flag and authoritative DB `cancel_requested` bit."""
    if redis is not None:
        flag = await redis.get(f"job:cancel:{job_id}")
        if flag:
            return True
    async with session_factory() as session:
        job = await JobRepository().get_by_id_system(session, job_id=job_id)
        return bool(job is not None and (job.cancel_requested or job.status == "cancelled"))


async def start_worker_job(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    redis: Redis | None,
    job_id: uuid.UUID | None,
    resource_type: str,
    resource_id: uuid.UUID,
    job_type: str,
) -> tuple[uuid.UUID | None, bool]:
    """Transition `queued -> running`, increment attempts, and emit SSE update."""
    repo = JobRepository()
    payload: dict[str, object] | None = None
    recipients: list[uuid.UUID] = []
    resolved_id: uuid.UUID | None = None
    cancelled = False

    async with session_factory() as session:
        job = (
            await repo.get_by_id_system(session, job_id=job_id, for_update=True)
            if job_id is not None
            else await repo.find_latest_for_resource_system(
                session,
                resource_type=resource_type,
                resource_id=resource_id,
                job_type=job_type,
            )
        )
        if job is None:
            return None, False

        resolved_id = job.id
        redis_flag = bool(redis is not None and await redis.get(f"job:cancel:{job.id}"))
        if job.status == "cancelled" or job.cancel_requested or redis_flag:
            job.status = "cancelled"
            job.cancel_requested = True
            job.finished_at = job.finished_at or datetime.now(UTC)
            cancelled = True
        elif job.status == "completed":
            return job.id, True
        else:
            job.status = "running"
            job.progress = max(job.progress, 10)
            job.attempts = job.attempts + 1
            job.started_at = job.started_at or datetime.now(UTC)

        await session.flush()
        await session.refresh(job)
        payload = job_event_payload(job)
        recipients = await _recipients_for_job(
            session, created_by=job.created_by, workspace_id=job.workspace_id
        )
        await session.commit()

    if payload is not None:
        await _publish_job_payload(
            redis=redis, settings=settings, recipients=recipients, payload=payload
        )
    return resolved_id, cancelled


async def advance_job_progress(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    redis: Redis | None,
    job_id: uuid.UUID | None,
    progress: int,
) -> None:
    """Update job progress or cancel atomically when cancel checkpoint fires."""
    if job_id is None:
        return
    repo = JobRepository()
    payload: dict[str, object] | None = None
    recipients: list[uuid.UUID] = []
    cancelled_now = False

    async with session_factory() as session:
        job = await repo.get_by_id_system(session, job_id=job_id, for_update=True)
        if job is None:
            return
        redis_flag = bool(redis is not None and await redis.get(f"job:cancel:{job.id}"))
        if job.cancel_requested or redis_flag or job.status == "cancelled":
            job.status = "cancelled"
            job.cancel_requested = True
            job.finished_at = job.finished_at or datetime.now(UTC)
            cancelled_now = True
        elif job.status == "running":
            job.progress = max(0, min(99, progress))

        await session.flush()
        await session.refresh(job)
        payload = job_event_payload(job)
        recipients = await _recipients_for_job(
            session, created_by=job.created_by, workspace_id=job.workspace_id
        )
        await session.commit()

    if payload is not None:
        await _publish_job_payload(
            redis=redis, settings=settings, recipients=recipients, payload=payload
        )
    if cancelled_now:
        raise JobCancelledError("Job cancelled at checkpoint.")


async def finish_worker_job(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    redis: Redis | None,
    job_id: uuid.UUID | None,
    result_json: dict[str, object] | None = None,
) -> None:
    """Mark a running job completed (progress=100) and emit terminal SSE update."""
    if job_id is None:
        return
    repo = JobRepository()
    payload: dict[str, object] | None = None
    recipients: list[uuid.UUID] = []

    async with session_factory() as session:
        job = await repo.get_by_id_system(session, job_id=job_id, for_update=True)
        if job is None or job.status == "cancelled":
            return
        job.status = "completed"
        job.progress = 100
        job.finished_at = datetime.now(UTC)
        job.result_json = result_json
        job.error_code = None
        job.error_message = None
        await session.flush()
        await session.refresh(job)
        payload = job_event_payload(job)
        recipients = await _recipients_for_job(
            session, created_by=job.created_by, workspace_id=job.workspace_id
        )
        await session.commit()

    if payload is not None:
        await _publish_job_payload(
            redis=redis, settings=settings, recipients=recipients, payload=payload
        )


async def fail_or_retry_worker_job(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    redis: Redis | None,
    queue: JobQueueService | None,
    job_id: uuid.UUID | None,
    error_code: str,
    error_message: str | None,
    retryable: bool = False,
    arq_func: str | None = None,
    args: tuple[object, ...] = (),
) -> None:
    """Retry with exponential backoff when retryable & attempts left, else dead-letter fail."""
    if job_id is None:
        return
    repo = JobRepository()
    safe_msg = sanitize_job_error_message(error_message)
    payload: dict[str, object] | None = None
    recipients: list[uuid.UUID] = []
    delay_seconds = 0
    queue_name = "analysis"
    should_requeue = False

    async with session_factory() as session:
        job = await repo.get_by_id_system(session, job_id=job_id, for_update=True)
        if job is None or job.status == "cancelled":
            return
        queue_name = job.queue_name
        if retryable and job.attempts < job.max_attempts:
            delay_seconds = compute_backoff_seconds(
                job.attempts, base_seconds=settings.job_retry_base_seconds
            )
            job.status = "queued"
            job.progress = 0
            job.next_retry_at = datetime.now(UTC) + timedelta(seconds=delay_seconds)
            job.error_code = error_code[:64]
            job.error_message = safe_msg
            should_requeue = True
        else:
            job.status = "failed"
            job.dead_lettered = True
            job.finished_at = datetime.now(UTC)
            job.error_code = error_code[:64]
            job.error_message = safe_msg

        await session.flush()
        await session.refresh(job)
        payload = job_event_payload(job)
        recipients = await _recipients_for_job(
            session, created_by=job.created_by, workspace_id=job.workspace_id
        )
        await session.commit()

    if should_requeue and queue is not None and arq_func is not None:
        q_target: Literal["analysis", "default"] = (
            "default" if queue_name == "default" else "analysis"
        )
        await queue.enqueue_delayed(
            arq_func,
            *args,
            defer_by_seconds=delay_seconds,
            queue=q_target,
            job_id=f"job:{job_id}:try:{delay_seconds}",
        )

    if payload is not None:
        await _publish_job_payload(
            redis=redis, settings=settings, recipients=recipients, payload=payload
        )
