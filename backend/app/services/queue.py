"""Async Redis/arq job queue producer used by API services."""

from arq.connections import ArqRedis, RedisSettings, create_pool

from app.core.config import Settings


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

    async def enqueue_file_validation(self, file_id: str) -> str | None:
        """Enqueue a file for worker-side validation and extraction."""
        pool = await self._get_pool()
        job = await pool.enqueue_job(
            "validate_and_extract_file",
            file_id,
            _job_id=f"validate:{file_id}",
        )
        return str(job.job_id) if job is not None else None

    async def enqueue_analysis(self, analysis_id: str) -> str | None:
        """Enqueue an analysis job for worker-side forensics/scoring execution."""
        pool = await self._get_pool()
        job = await pool.enqueue_job(
            "run_analysis_job",
            analysis_id,
            _job_id=f"analyze:{analysis_id}",
        )
        return str(job.job_id) if job is not None else None

    async def close(self) -> None:
        """Close the underlying Redis pool cleanly on shutdown."""
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None
