"""Worker task on `queue: default` for SSRF-safe HMAC-signed webhook delivery."""

import json
import time
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import structlog
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.ssrf import (
    DnsResolver,
    SsrfBlockedError,
    sign_webhook_payload,
    validate_webhook_url,
)
from app.models.sharing_export_api import Webhook, WebhookDelivery
from app.services.queue import JobQueueService

logger = structlog.get_logger(__name__)

WEBHOOK_RETRY_BACKOFF_SECONDS: tuple[int, ...] = (30, 120, 600, 3600, 21600)
MAX_WEBHOOK_ATTEMPTS = 5


async def _schedule_retry_or_fail(
    session: AsyncSession,
    *,
    delivery: WebhookDelivery,
    http_status: int | None,
    response_snippet: str | None,
    error_reason: str,
    queue: JobQueueService | None,
) -> str:
    now = datetime.now(UTC)
    delivery.http_status = http_status
    delivery.response_snippet = response_snippet[:256] if response_snippet else None
    delivery.error_reason = error_reason[:256]

    if delivery.attempt_no < MAX_WEBHOOK_ATTEMPTS:
        delay_idx = min(max(delivery.attempt_no - 1, 0), len(WEBHOOK_RETRY_BACKOFF_SECONDS) - 1)
        delay_sec = WEBHOOK_RETRY_BACKOFF_SECONDS[delay_idx]
        delivery.status = "retrying"
        delivery.next_retry_at = now + timedelta(seconds=delay_sec)
        next_attempt = delivery.attempt_no + 1
        await session.commit()
        if queue is not None:
            await queue.enqueue_delayed(
                "deliver_webhook_job",
                str(delivery.id),
                defer_by_seconds=delay_sec,
                queue="default",
                job_id=f"whdel:{delivery.id}:try{next_attempt}",
            )
        return "retrying"

    delivery.status = "failed"
    delivery.next_retry_at = None
    delivery.delivered_at = now
    await session.commit()
    return "failed"


async def process_webhook_delivery(
    *,
    delivery_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    queue: JobQueueService | None = None,
    dns_resolver: DnsResolver | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """Deliver a single webhook event with resolve-and-pin SSRF defense and HMAC-SHA256."""
    async with session_factory() as session:
        delivery = await session.get(WebhookDelivery, delivery_id)
        if delivery is None:
            return "missing"

        webhook = await session.get(Webhook, delivery.webhook_id)
        if webhook is None or not webhook.is_active:
            delivery.status = "failed"
            delivery.error_reason = "WEBHOOK_INACTIVE"
            delivery.delivered_at = datetime.now(UTC)
            await session.commit()
            return "skipped"

        if delivery.status == "retrying":
            delivery.attempt_no += 1

        # Re-validate URL and pin resolved IP at delivery time (prevents DNS rebinding)
        try:
            target = validate_webhook_url(webhook.url, resolver=dns_resolver)
        except SsrfBlockedError as exc:
            delivery.status = "failed"
            delivery.error_reason = f"SSRF_BLOCKED:{exc.reason_code}"
            delivery.next_retry_at = None
            delivery.delivered_at = datetime.now(UTC)
            await session.commit()
            logger.warning(
                "webhook_delivery_ssrf_blocked",
                delivery_id=str(delivery.id),
                reason=exc.reason_code,
            )
            return "ssrf_blocked"

        fernet = Fernet(settings.effective_webhook_fernet_key())
        signing_secret = fernet.decrypt(webhook.signing_secret_encrypted.encode("utf-8")).decode(
            "utf-8"
        )

        envelope = {
            "id": str(delivery.event_id),
            "event": delivery.event_type,
            "workspace_id": str(webhook.workspace_id),
            "delivery_id": str(delivery.id),
            "attempt": delivery.attempt_no,
            "data": delivery.payload_json,
        }
        body_bytes = json.dumps(envelope, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ts = int(time.time())
        sig_header = sign_webhook_payload(signing_secret, ts, body_bytes)

        headers = {
            "Host": target.hostname,
            "Content-Type": "application/json",
            "User-Agent": "AIDetector-Webhook/2.0",
            "X-AIDetector-Event": delivery.event_type,
            "X-AIDetector-Delivery": str(delivery.id),
            "X-AIDetector-Signature": sig_header,
        }

        timeout = httpx.Timeout(
            connect=float(settings.webhook_connect_timeout_seconds),
            read=float(settings.webhook_read_timeout_seconds),
            write=float(settings.webhook_read_timeout_seconds),
            pool=5.0,
        )

        try:
            async with httpx.AsyncClient(
                follow_redirects=False,
                timeout=timeout,
                transport=transport,
            ) as client:
                resp = await client.post(
                    target.pinned_request_url,
                    content=body_bytes,
                    headers=headers,
                    extensions={"sni_hostname": target.hostname},
                )
        except httpx.HTTPError as exc:
            logger.warning(
                "webhook_delivery_network_error",
                delivery_id=str(delivery.id),
                attempt=delivery.attempt_no,
                error=type(exc).__name__,
            )
            return await _schedule_retry_or_fail(
                session,
                delivery=delivery,
                http_status=None,
                response_snippet=None,
                error_reason=f"NETWORK_ERROR:{type(exc).__name__}",
                queue=queue,
            )

        snippet = resp.text[:256] if resp.text else ""
        if 200 <= resp.status_code < 300:
            delivery.status = "delivered"
            delivery.http_status = resp.status_code
            delivery.response_snippet = snippet
            delivery.error_reason = None
            delivery.next_retry_at = None
            delivery.delivered_at = datetime.now(UTC)
            await session.commit()
            return "delivered"

        if 300 <= resp.status_code < 400:
            # Never follow redirects (prevents SSRF bypass to internal hosts)
            delivery.status = "failed"
            delivery.http_status = resp.status_code
            delivery.response_snippet = snippet
            delivery.error_reason = "REDIRECT_BLOCKED"
            delivery.next_retry_at = None
            delivery.delivered_at = datetime.now(UTC)
            await session.commit()
            return "redirect_blocked"

        return await _schedule_retry_or_fail(
            session,
            delivery=delivery,
            http_status=resp.status_code,
            response_snippet=snippet,
            error_reason=f"HTTP_{resp.status_code}",
            queue=queue,
        )
