"""HTTP-agnostic Redis Streams + Pub/Sub realtime SSE event hub & connection limiter."""

import asyncio
import json
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

import structlog
from redis.asyncio import Redis

from app.core.config import Settings

logger = structlog.get_logger(__name__)

_STREAM_ID_RE = re.compile(r"^\d+(-\d+)?$")
_SENSITIVE_EVENT_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "api_key",
        "signing_secret",
        "object_key",
        "extracted_text_key",
    }
)


def _user_stream_key(user_id: uuid.UUID) -> str:
    return f"events:stream:u:{user_id}"


def _user_pubsub_channel(user_id: uuid.UUID) -> str:
    return f"events:pubsub:u:{user_id}"


def _user_conn_key(user_id: uuid.UUID) -> str:
    return f"sse:conn:u:{user_id}"


def _sanitize_event_data(raw: dict[str, object]) -> dict[str, object]:
    """Strip any forbidden credential/storage keys recursively from realtime events."""
    clean: dict[str, object] = {}
    for k, v in raw.items():
        if k.lower() in _SENSITIVE_EVENT_KEYS:
            continue
        if isinstance(v, dict):
            clean[k] = _sanitize_event_data(cast(dict[str, object], v))
        else:
            clean[k] = v
    return clean


@dataclass(frozen=True, slots=True)
class RealtimeEventEnvelope:
    """Single Redis-backed realtime SSE frame."""

    event_id: str
    event_type: str
    data: dict[str, object]


class SseConnectionLimiter:
    """Bounded per-user SSE connection guard backed by Redis Sorted Set expiry scores."""

    def __init__(self, redis: Redis, *, max_concurrent: int, slot_ttl_seconds: int = 3660) -> None:
        self._redis = redis
        self._max_concurrent = max_concurrent
        self._slot_ttl_seconds = slot_ttl_seconds

    async def acquire(self, user_id: uuid.UUID) -> str | None:
        """Attempt to claim an SSE slot; return connection ID or None when limit exceeded."""
        key = _user_conn_key(user_id)
        now = time.time()
        await self._redis.zremrangebyscore(key, "-inf", now)
        active = int(await self._redis.zcard(key))
        if active >= self._max_concurrent:
            return None
        conn_id = uuid.uuid4().hex
        expires_score = now + float(self._slot_ttl_seconds)
        await self._redis.zadd(key, {conn_id: expires_score})
        await self._redis.expire(key, self._slot_ttl_seconds + 60)
        return conn_id

    async def release(self, user_id: uuid.UUID, conn_id: str) -> None:
        """Release a previously claimed SSE slot safely."""
        key = _user_conn_key(user_id)
        await self._redis.zrem(key, conn_id)


def format_sse_frame(*, event: str, data: dict[str, object], event_id: str | None = None) -> str:
    """Format a standards-compliant Server-Sent Event frame with optional stream ID."""
    parts: list[str] = []
    if event_id:
        parts.append(f"id: {event_id}")
    parts.append(f"event: {event}")
    parts.append(f"data: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}")
    return "\n".join(parts) + "\n\n"


class RealtimePublisher:
    """Publish scoped events via Redis Stream (replay buffer) + Redis Pub/Sub."""

    def __init__(self, redis: Redis, settings: Settings) -> None:
        self._redis = redis
        self._buffer_ttl = settings.sse_stream_buffer_ttl_seconds
        self._max_events = settings.sse_stream_max_events

    async def publish_to_users(
        self,
        user_ids: Iterable[uuid.UUID],
        *,
        event_type: str,
        data: dict[str, object],
    ) -> dict[uuid.UUID, str]:
        """Publish an event to each unique recipient user's personal stream & pubsub."""
        sanitized = _sanitize_event_data(data)
        encoded = json.dumps(sanitized, ensure_ascii=False, separators=(",", ":"))
        stream_ids: dict[uuid.UUID, str] = {}
        seen: set[uuid.UUID] = set()
        for uid in user_ids:
            if uid in seen:
                continue
            seen.add(uid)
            stream_key = _user_stream_key(uid)
            raw_id = await cast(
                Awaitable[object],
                self._redis.xadd(
                    stream_key,
                    {"event": event_type, "data": encoded},
                    maxlen=self._max_events,
                    approximate=True,
                ),
            )
            stream_id = str(raw_id)
            await self._redis.expire(stream_key, self._buffer_ttl)
            pubsub_payload = json.dumps(
                {"id": stream_id, "event": event_type, "data": sanitized},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            await self._redis.publish(_user_pubsub_channel(uid), pubsub_payload)
            stream_ids[uid] = stream_id
        return stream_ids

    async def publish_user_event(
        self, user_id: uuid.UUID, *, event_type: str, data: dict[str, object]
    ) -> str | None:
        """Convenience wrapper delivering one event to a single user."""
        result = await self.publish_to_users([user_id], event_type=event_type, data=data)
        return result.get(user_id)

    async def read_replay_since(
        self, user_id: uuid.UUID, *, last_event_id: str | None, count: int = 200
    ) -> list[RealtimeEventEnvelope]:
        """Read missed events strictly after `last_event_id` from user's Redis Stream."""
        if not last_event_id or not _STREAM_ID_RE.match(last_event_id.strip()):
            return []
        stream_key = _user_stream_key(user_id)
        try:
            entries = await cast(
                Awaitable[list[tuple[str, dict[str, str]]]],
                self._redis.xrange(
                    stream_key, min=f"({last_event_id.strip()}", max="+", count=count
                ),
            )
        except Exception:
            logger.warning("sse_replay_read_failed", user_id=str(user_id))
            return []
        envelopes: list[RealtimeEventEnvelope] = []
        for entry_id, fields in entries:
            ev_type = str(fields.get("event", "message"))
            raw_data = fields.get("data", "{}")
            try:
                parsed = json.loads(raw_data)
                if not isinstance(parsed, dict):
                    parsed = {}
            except Exception:
                parsed = {}
            envelopes.append(
                RealtimeEventEnvelope(
                    event_id=str(entry_id),
                    event_type=ev_type,
                    data=cast(dict[str, object], parsed),
                )
            )
        return envelopes

    async def stream_user_sse(
        self,
        *,
        user_id: uuid.UUID,
        last_event_id: str | None,
        token_expires_at: datetime | None,
        heartbeat_seconds: float,
        max_duration_seconds: float,
        is_disconnected: Callable[[], Awaitable[bool]],
        limiter: SseConnectionLimiter,
        conn_id: str,
    ) -> AsyncIterator[str]:
        """Yield SSE replay + live Pub/Sub frames with deterministic cleanup and JWT check."""
        pubsub = self._redis.pubsub()
        channel = _user_pubsub_channel(user_id)
        seen_ids: set[str] = set()
        started_mono = time.monotonic()
        last_ping_mono = started_mono

        try:
            await pubsub.subscribe(channel)
            if last_event_id:
                missed = await self.read_replay_since(user_id, last_event_id=last_event_id)
                for env in missed:
                    seen_ids.add(env.event_id)
                    yield format_sse_frame(
                        event=env.event_type,
                        data=env.data,
                        event_id=env.event_id,
                    )
            else:
                yield format_sse_frame(
                    event="connected",
                    data={"user_id": str(user_id), "connected_at": datetime.now(UTC).isoformat()},
                )

            while True:
                if await is_disconnected():
                    break
                now_utc = datetime.now(UTC)
                if token_expires_at is not None and now_utc >= token_expires_at:
                    yield format_sse_frame(
                        event="error",
                        data={
                            "code": "AUTH_TOKEN_EXPIRED",
                            "message": "Phiên truy cập đã hết hạn, vui lòng làm mới token.",
                        },
                    )
                    break
                now_mono = time.monotonic()
                if now_mono - started_mono >= max_duration_seconds:
                    break

                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.25)
                if msg is not None and msg.get("type") == "message":
                    raw_payload = msg.get("data")
                    if isinstance(raw_payload, bytes):
                        raw_payload = raw_payload.decode("utf-8", errors="ignore")
                    if isinstance(raw_payload, str):
                        try:
                            decoded = json.loads(raw_payload)
                        except Exception:
                            decoded = None
                        if isinstance(decoded, dict):
                            ev_id = str(decoded.get("id") or "")
                            if ev_id and ev_id in seen_ids:
                                continue
                            if ev_id:
                                seen_ids.add(ev_id)
                            ev_type = str(decoded.get("event") or "message")
                            ev_data = decoded.get("data")
                            safe_data = (
                                cast(dict[str, object], ev_data)
                                if isinstance(ev_data, dict)
                                else {}
                            )
                            yield format_sse_frame(
                                event=ev_type,
                                data=safe_data,
                                event_id=ev_id or None,
                            )
                            last_ping_mono = time.monotonic()
                            continue

                if now_mono - last_ping_mono >= heartbeat_seconds:
                    yield ": ping\n\n"
                    last_ping_mono = now_mono
                else:
                    await asyncio.sleep(0.05)
        finally:
            try:
                await pubsub.unsubscribe(channel)
            except Exception as exc:
                logger.debug("sse_pubsub_unsubscribe_failed", error=str(exc))
            try:
                close_fn = cast(
                    Callable[[], Awaitable[None]] | None,
                    getattr(pubsub, "aclose", None),
                )
                if close_fn is not None:
                    await close_fn()
            except Exception as exc:
                logger.debug("sse_pubsub_close_failed", error=str(exc))
            await limiter.release(user_id, conn_id)
