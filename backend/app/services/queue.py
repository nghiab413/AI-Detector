"""Async Redis/arq job queue producer supporting separate `analysis` and `default` queues."""

from datetime import timedelta
from typing import Literal

from arq.connections import ArqRedis, RedisSettings, create_pool

from app.core.config import Settings
from app.core.i18n import DEFAULT_LOCALE, normalize_locale

QueueName = Literal["analysis", "default"]

_QUEUE_MAP: dict[QueueName, str] = {
    "analysis": "arq:analysis",
    "default": "arq:default",
}


def build_arq_redis_settings(settings: Settings, *, db: int = 0) -> RedisSettings:
    """Build arq RedisSettings using Docker-secret Redis password."""
    return RedisSettings(
        host=settings.redis_host,
        port=settings.redis_port,
        database=db,
        password=settings.redis_password.get_secret_value(),
        conn_timeout=5,
    )


class JobQueueService:
    """Thin async producer for enqueueing background worker tasks on Redis/arq."""

    def __init__(self, settings: Settings, *, db: int = 0) -> None:
        self._redis_settings = build_arq_redis_settings(settings, db=db)
        self._pool: ArqRedis | None = None

    async def _get_pool(self) -> ArqRedis:
        if self._pool is None:
            self._pool = await create_pool(self._redis_settings)
        return self._pool

    async def enqueue(
        self,
        job_type: str,
        *args: object,
        queue: QueueName = "default",
        job_id: str | None = None,
    ) -> str | None:
        """Enqueue a named task on either the `analysis` or `default` arq queue."""
        pool = await self._get_pool()
        job = await pool.enqueue_job(
            job_type,
            *args,
            _job_id=job_id,
            _queue_name=_QUEUE_MAP[queue],
        )
        return str(job.job_id) if job is not None else None

    async def enqueue_file_validation(self, file_id: str) -> str | None:
        """Enqueue a file for worker-side validation and extraction on `analysis` queue."""
        return await self.enqueue(
            "validate_and_extract_file",
            file_id,
            queue="analysis",
            job_id=f"validate:{file_id}",
        )

    async def enqueue_document_validation(self, version_id: str) -> str | None:
        """Enqueue a Phase 7 DocumentVersion for validation, dedupe & extraction."""
        return await self.enqueue(
            "validate_document_version_job",
            version_id,
            queue="analysis",
            job_id=f"docval:{version_id}",
        )

    async def enqueue_analysis(
        self, analysis_id: str, *, output_language: str = DEFAULT_LOCALE
    ) -> str | None:
        """Enqueue an analysis job for worker-side AI forensics/scoring on `analysis` queue."""
        lang = normalize_locale(output_language)
        return await self.enqueue(
            "run_analysis_job",
            analysis_id,
            lang,
            queue="analysis",
            job_id=f"analyze:{analysis_id}",
        )

    async def enqueue_avatar_processing(self, *, user_id: str, raw_object_key: str) -> str | None:
        """Enqueue EXIF-stripping avatar processing on `analysis` queue."""
        return await self.enqueue(
            "process_avatar_job",
            user_id,
            raw_object_key,
            queue="analysis",
        )

    async def enqueue_workspace_cover_processing(
        self,
        *,
        workspace_id: str,
        actor_user_id: str,
        raw_object_key: str,
    ) -> str | None:
        """Enqueue EXIF-stripping workspace cover processing on `analysis` queue."""
        return await self.enqueue(
            "process_workspace_cover_job",
            workspace_id,
            actor_user_id,
            raw_object_key,
            queue="analysis",
        )

    async def enqueue_delayed(
        self,
        job_type: str,
        *args: object,
        defer_by_seconds: int = 0,
        queue: QueueName = "default",
        job_id: str | None = None,
    ) -> str | None:
        """Enqueue a task with optional exponential backoff delay (`defer_by`)."""
        pool = await self._get_pool()
        job = await pool.enqueue_job(
            job_type,
            *args,
            _job_id=job_id,
            _queue_name=_QUEUE_MAP[queue],
            _defer_by=timedelta(seconds=max(0, defer_by_seconds)) if defer_by_seconds > 0 else None,
        )
        return str(job.job_id) if job is not None else None

    async def enqueue_document_scan(
        self, version_id: str, *, job_id: str | None = None
    ) -> str | None:
        """Enqueue a Phase 8 document version scan job onto the `analysis` queue."""
        return await self.enqueue(
            "scan_document_version_job",
            version_id,
            job_id,
            queue="analysis",
            job_id=job_id or f"scan:{version_id}",
        )

    async def enqueue_email(
        self,
        *,
        to_email: str,
        subject: str,
        template_name: str,
        context: dict[str, object],
        text_fallback: str | None = None,
        locale: str | None = None,
    ) -> str | None:
        """Enqueue an outgoing templated email on the `default` queue."""
        return await self.enqueue(
            "send_email_job",
            to_email,
            subject,
            template_name,
            context,
            text_fallback,
            locale,
            queue="default",
        )

    async def close(self) -> None:
        """Close the underlying Redis pool cleanly on shutdown."""
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None
