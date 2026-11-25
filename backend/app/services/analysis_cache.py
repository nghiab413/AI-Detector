"""Owner-scoped content-hash + algorithm-version cache for analysis scoring results."""

import hashlib
import uuid
from typing import Protocol

from pydantic import BaseModel
from redis.asyncio import Redis


def compute_content_sha256(content: str | bytes) -> str:
    """Compute canonical SHA-256 hex digest for text or binary content."""
    raw = content.encode("utf-8") if isinstance(content, str) else content
    return hashlib.sha256(raw).hexdigest()


def build_cache_key(
    *,
    owner_id: uuid.UUID | str,
    content_sha256: str,
    algorithm_version: str,
) -> str:
    """Build strictly owner-scoped cache key so users never share cached analysis entries."""
    return f"analysis:cache:{owner_id}:{algorithm_version}:{content_sha256}"


class AnalysisCache[TReport: BaseModel](Protocol):
    """Cache interface keyed by (owner_id, content_sha256, algorithm_version)."""

    async def get(
        self,
        *,
        owner_id: uuid.UUID | str,
        content_sha256: str,
        algorithm_version: str,
        model_cls: type[TReport],
    ) -> TReport | None:
        """Fetch cached report if present, else None."""
        ...

    async def set(
        self,
        *,
        owner_id: uuid.UUID | str,
        content_sha256: str,
        algorithm_version: str,
        report: TReport,
        ttl_seconds: int = 86_400,
    ) -> None:
        """Store serialized report under owner-scoped key with TTL."""
        ...


class InMemoryAnalysisCache[TReport: BaseModel]:
    """Deterministic in-memory cache implementation for unit tests and local pipelines."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    async def get(
        self,
        *,
        owner_id: uuid.UUID | str,
        content_sha256: str,
        algorithm_version: str,
        model_cls: type[TReport],
    ) -> TReport | None:
        key = build_cache_key(
            owner_id=owner_id,
            content_sha256=content_sha256,
            algorithm_version=algorithm_version,
        )
        raw = self._store.get(key)
        if raw is None:
            return None
        return model_cls.model_validate_json(raw)

    async def set(
        self,
        *,
        owner_id: uuid.UUID | str,
        content_sha256: str,
        algorithm_version: str,
        report: TReport,
        ttl_seconds: int = 86_400,
    ) -> None:
        del ttl_seconds
        key = build_cache_key(
            owner_id=owner_id,
            content_sha256=content_sha256,
            algorithm_version=algorithm_version,
        )
        self._store[key] = report.model_dump_json()


class RedisAnalysisCache[TReport: BaseModel]:
    """Redis-backed owner-scoped analysis result cache (stored as validated JSON)."""

    def __init__(self, redis_client: Redis) -> None:
        self._redis = redis_client

    async def get(
        self,
        *,
        owner_id: uuid.UUID | str,
        content_sha256: str,
        algorithm_version: str,
        model_cls: type[TReport],
    ) -> TReport | None:
        key = build_cache_key(
            owner_id=owner_id,
            content_sha256=content_sha256,
            algorithm_version=algorithm_version,
        )
        raw = await self._redis.get(key)
        if raw is None:
            return None
        text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        return model_cls.model_validate_json(text)

    async def set(
        self,
        *,
        owner_id: uuid.UUID | str,
        content_sha256: str,
        algorithm_version: str,
        report: TReport,
        ttl_seconds: int = 86_400,
    ) -> None:
        key = build_cache_key(
            owner_id=owner_id,
            content_sha256=content_sha256,
            algorithm_version=algorithm_version,
        )
        await self._redis.set(key, report.model_dump_json(), ex=max(60, ttl_seconds))
