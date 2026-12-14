"""Redis corpus invalidation & cached similarity check helper (Phase 10)."""

import json
import uuid
from dataclasses import dataclass

from redis.asyncio import Redis

_CORPUS_KEY_PREFIX = "aidetector:sim_corpus"
_GLOBAL_CROSS_KEY = f"{_CORPUS_KEY_PREFIX}:global_cross"
_CACHE_KEY_PREFIX = "aidetector:sim_cache"
_CACHE_TTL_SECONDS = 3600


@dataclass(frozen=True, slots=True)
class CachedSimilarityOutcome:
    """Serialized similarity check output stored safely per corpus epoch."""

    similarity_score: float
    matched_word_count: int
    total_word_count: int
    cross_workspace_included: bool
    matches: list[dict[str, object]]


async def bump_workspace_corpus_version(
    redis: Redis | None,
    *,
    workspace_id: uuid.UUID,
    include_cross_global: bool = False,
) -> None:
    """Increment corpus version counter so cached similarity entries invalidate on change."""
    if redis is None:
        return
    try:
        await redis.incr(f"{_CORPUS_KEY_PREFIX}:{workspace_id}")
        if include_cross_global:
            await redis.incr(_GLOBAL_CROSS_KEY)
    except Exception:
        return


async def get_corpus_version_token(
    redis: Redis | None,
    *,
    workspace_id: uuid.UUID,
    allow_cross_workspace: bool,
) -> str:
    """Return deterministic corpus token combining local workspace + cross-ws opt-in epoch."""
    if redis is None:
        return "0:0"
    try:
        ws_val = await redis.get(f"{_CORPUS_KEY_PREFIX}:{workspace_id}")
        ws_num = str(ws_val or "0")
        if not allow_cross_workspace:
            return f"{ws_num}:0"
        global_val = await redis.get(_GLOBAL_CROSS_KEY)
        return f"{ws_num}:{global_val or '0'}"
    except Exception:
        return "0:0"


def build_similarity_cache_key(
    *,
    version_sha256: str,
    workspace_id: uuid.UUID,
    corpus_version: str,
    exclude_quotes: bool,
    exclude_references: bool,
    allow_cross_workspace: bool,
) -> str:
    """Construct cache key binding content SHA-256 + workspace + corpus epoch + options."""
    flags = f"q{int(exclude_quotes)}_r{int(exclude_references)}_c{int(allow_cross_workspace)}"
    return f"{_CACHE_KEY_PREFIX}:{workspace_id}:{version_sha256}:{corpus_version}:{flags}"


async def get_cached_similarity(
    redis: Redis | None, *, cache_key: str
) -> CachedSimilarityOutcome | None:
    """Fetch cached similarity calculation if present and well-formed."""
    if redis is None:
        return None
    try:
        raw = await redis.get(cache_key)
        if not raw:
            return None
        data = json.loads(raw)
        return CachedSimilarityOutcome(
            similarity_score=float(data["similarity_score"]),
            matched_word_count=int(data["matched_word_count"]),
            total_word_count=int(data["total_word_count"]),
            cross_workspace_included=bool(data["cross_workspace_included"]),
            matches=list(data.get("matches", [])),
        )
    except Exception:
        return None


async def set_cached_similarity(
    redis: Redis | None,
    *,
    cache_key: str,
    outcome: CachedSimilarityOutcome,
) -> None:
    """Store deterministic similarity calculation with bounded TTL."""
    if redis is None:
        return
    try:
        payload = json.dumps(
            {
                "similarity_score": outcome.similarity_score,
                "matched_word_count": outcome.matched_word_count,
                "total_word_count": outcome.total_word_count,
                "cross_workspace_included": outcome.cross_workspace_included,
                "matches": outcome.matches,
            },
            ensure_ascii=False,
        )
        await redis.set(cache_key, payload, ex=_CACHE_TTL_SECONDS)
    except Exception:
        return
