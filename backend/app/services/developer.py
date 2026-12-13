"""Layer 3: HTTP-agnostic Personal API Keys (`Bearer ak_...`), Webhooks & OpenAPI service."""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import cast

from cryptography.fernet import Fernet
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.policy import AccessScope, Permission
from app.core.ssrf import DnsResolver, SsrfBlockedError, validate_webhook_url
from app.models.sharing_export_api import ApiKey, Webhook, WebhookDelivery
from app.models.user import User
from app.repositories.share_export_repository import ShareExportRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.sharing_export_api import (
    ApiKeyCreateRequest,
    ApiKeyCreateResponse,
    ApiKeyListResponse,
    ApiKeyOut,
    WebhookCreateRequest,
    WebhookCreateResponse,
    WebhookDeliveryListResponse,
    WebhookDeliveryOut,
    WebhookDeliveryStatusLiteral,
    WebhookListResponse,
    WebhookOut,
    WebhookUpdateRequest,
)
from app.services.audit import AuditService
from app.services.auth import RequestContext

API_KEY_PREFIX_TAG = "ak_"

SCOPE_TO_PERMISSIONS: dict[str, frozenset[Permission]] = {
    "documents:read": frozenset(
        {Permission.WORKSPACE_READ, Permission.CAMPAIGN_READ, Permission.DOCUMENT_READ}
    ),
    "documents:write": frozenset({Permission.DOCUMENT_CREATE, Permission.DOCUMENT_UPDATE}),
    "analyses:read": frozenset({Permission.ANALYSIS_READ, Permission.JOB_READ}),
    "similarity:read": frozenset({Permission.SIMILARITY_READ, Permission.REFERENCE_READ}),
    "reviews:read": frozenset({Permission.REVIEW_READ, Permission.NOTE_READ}),
    "exports:create": frozenset({Permission.EXPORT_CREATE, Permission.JOB_READ}),
}


@dataclass(frozen=True, slots=True)
class AuthenticatedApiKey:
    """Verified API key principal resolved in `get_current_user`."""

    user: User
    api_key_id: uuid.UUID
    allowed_permissions: frozenset[Permission]


@dataclass(frozen=True, slots=True)
class WebhookDispatchTask:
    """Post-commit `worker-default` delivery task."""

    delivery_id: uuid.UUID


def hash_api_key(raw_key: str) -> str:
    """Compute SHA-256 hex digest of an `ak_...` personal API key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def permissions_for_api_key_scopes(scopes: list[str]) -> frozenset[Permission]:
    """Expand API key scope strings into the maximum allowed `Permission` subset."""
    perms: set[Permission] = set()
    for sc in scopes:
        perms.update(SCOPE_TO_PERMISSIONS.get(sc, frozenset()))
    return frozenset(perms)


def _map_api_key_out(row: ApiKey) -> ApiKeyOut:
    return ApiKeyOut(
        id=row.id,
        name=row.name,
        key_prefix=row.key_prefix,
        scopes=list(row.scopes),
        expires_at=row.expires_at,
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
        created_at=row.created_at,
    )


def _map_webhook_out(row: Webhook) -> WebhookOut:
    return WebhookOut(
        id=row.id,
        workspace_id=row.workspace_id,
        url=row.url,
        events=list(row.events),
        is_active=row.is_active,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _map_delivery_out(row: WebhookDelivery) -> WebhookDeliveryOut:
    return WebhookDeliveryOut(
        id=row.id,
        webhook_id=row.webhook_id,
        event_type=row.event_type,
        event_id=row.event_id,
        attempt_no=row.attempt_no,
        status=cast(WebhookDeliveryStatusLiteral, row.status),
        http_status=row.http_status,
        response_snippet=row.response_snippet,
        error_reason=row.error_reason,
        next_retry_at=row.next_retry_at,
        delivered_at=row.delivered_at,
        created_at=row.created_at,
    )


class DeveloperService:
    """Business logic for Personal API Keys, SSRF-safe Webhooks & public OpenAPI docs."""

    def __init__(
        self,
        *,
        settings: Settings,
        audit: AuditService,
        redis: Redis | None = None,
        repo: ShareExportRepository | None = None,
        dns_resolver: DnsResolver | None = None,
    ) -> None:
        self._settings = settings
        self._audit = audit
        self._redis = redis
        self._repo = repo or ShareExportRepository()
        self._dns_resolver = dns_resolver
        self._fernet = Fernet(settings.effective_webhook_fernet_key())

    def encrypt_signing_secret(self, secret: str) -> str:
        """Encrypt webhook HMAC signing secret at rest using Fernet."""
        return self._fernet.encrypt(secret.encode("utf-8")).decode("ascii")

    def decrypt_signing_secret(self, token: str) -> str:
        """Decrypt stored webhook signing secret for outbound HMAC signing."""
        return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")

    # --- Personal API Keys ---

    async def create_api_key(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        payload: ApiKeyCreateRequest,
        ctx: RequestContext,
    ) -> ApiKeyCreateResponse:
        """Generate a scoped `ak_<prefix>_<secret>` API key and return raw secret once."""
        if payload.expires_in_days > self._settings.api_key_max_ttl_days:
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="VALIDATION_ERROR",
                message="Thời hạn API key vượt quá giới hạn cho phép.",
                message_key="VALIDATION_ERROR",
            )
        prefix_part = secrets.token_hex(4)
        secret_part = secrets.token_urlsafe(32)
        raw_key = f"{API_KEY_PREFIX_TAG}{prefix_part}_{secret_part}"
        key_prefix = f"{API_KEY_PREFIX_TAG}{prefix_part}"
        expires_at = datetime.now(UTC) + timedelta(days=payload.expires_in_days)

        row = await self._repo.create_api_key(
            session,
            key=ApiKey(
                user_id=scope.actor_id,
                name=payload.name,
                key_prefix=key_prefix,
                key_hash=hash_api_key(raw_key),
                scopes=list(payload.scopes),
                expires_at=expires_at,
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="api_key.created",
                actor_user_id=scope.actor_id,
                resource_type="api_key",
                resource_id=row.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"key_prefix": key_prefix, "scopes": list(payload.scopes)},
            ),
        )
        return ApiKeyCreateResponse(api_key=_map_api_key_out(row), raw_key=raw_key)

    async def list_api_keys(
        self, session: AsyncSession, *, scope: AccessScope
    ) -> ApiKeyListResponse:
        """List caller's own personal API keys (prefix only)."""
        rows = await self._repo.list_api_keys_scoped(session, scope=scope)
        return ApiKeyListResponse(items=[_map_api_key_out(r) for r in rows])

    async def revoke_api_key(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        key_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Revoke caller's own API key immediately."""
        row = await self._repo.get_api_key_scoped(session, scope=scope, key_id=key_id)
        if row is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy API key.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if row.revoked_at is None:
            row.revoked_at = datetime.now(UTC)
            await session.flush()
            await self._audit.record(
                session,
                AuditEventCreate(
                    event_type="api_key.revoked",
                    actor_user_id=scope.actor_id,
                    resource_type="api_key",
                    resource_id=row.id,
                    outcome="success",
                    request_id=ctx.request_id,
                    ip_address=ctx.ip_address,
                    metadata={"key_prefix": row.key_prefix},
                ),
            )

    async def authenticate_api_key(
        self,
        session: AsyncSession,
        *,
        raw_key: str,
    ) -> AuthenticatedApiKey:
        """Verify `Bearer ak_...` key, check expiry/revocation, enforce per-key rate limit."""
        loaded = await self._repo.get_api_key_by_hash_system(
            session, key_hash=hash_api_key(raw_key)
        )
        if loaded is None:
            raise AppError(
                status_code=HTTPStatus.UNAUTHORIZED,
                code="API_KEY_INVALID",
                message="API key không hợp lệ.",
                message_key="API_KEY_INVALID",
            )
        key_row, user = loaded
        now = datetime.now(UTC)
        if key_row.revoked_at is not None or not user.is_active or user.status != "active":
            raise AppError(
                status_code=HTTPStatus.UNAUTHORIZED,
                code="API_KEY_INVALID",
                message="API key đã bị thu hồi hoặc tài khoản không hoạt động.",
                message_key="API_KEY_INVALID",
            )
        if key_row.expires_at <= now:
            raise AppError(
                status_code=HTTPStatus.UNAUTHORIZED,
                code="API_KEY_EXPIRED",
                message="API key đã hết hạn.",
                message_key="API_KEY_EXPIRED",
            )

        if self._redis is not None:
            rl_key = f"rl:apikey:{key_row.id}"
            count = int(await self._redis.incr(rl_key))
            if count == 1:
                await self._redis.expire(rl_key, 60)
            if count > self._settings.api_key_rate_limit_per_minute:
                raise AppError(
                    status_code=HTTPStatus.TOO_MANY_REQUESTS,
                    code="RATE_LIMITED",
                    message="API key vượt quá giới hạn tần suất gọi mỗi phút.",
                    message_key="RATE_LIMITED",
                )

        await self._repo.touch_api_key_last_used_system(session, key_id=key_row.id, now=now)
        return AuthenticatedApiKey(
            user=user,
            api_key_id=key_row.id,
            allowed_permissions=permissions_for_api_key_scopes(list(key_row.scopes)),
        )

    # --- Webhooks ---

    def _validate_url_or_raise(self, url: str) -> str:
        try:
            validated = validate_webhook_url(url, resolver=self._dns_resolver)
            return validated.original_url
        except SsrfBlockedError as exc:
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="WEBHOOK_URL_BLOCKED",
                message=exc.message,
                message_key="WEBHOOK_URL_BLOCKED",
            ) from exc

    async def create_webhook(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        payload: WebhookCreateRequest,
        ctx: RequestContext,
    ) -> WebhookCreateResponse:
        """Validate SSRF rules, encrypt HMAC secret at rest, and return signing secret once."""
        assert scope.workspace_id is not None
        existing_count = await self._repo.count_webhooks_scoped(session, scope=scope)
        if existing_count >= self._settings.webhook_max_per_workspace:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="WEBHOOK_QUOTA_EXCEEDED",
                message="Workspace đã đạt giới hạn số lượng webhook tối đa.",
                message_key="WEBHOOK_QUOTA_EXCEEDED",
            )
        safe_url = self._validate_url_or_raise(payload.url)
        raw_secret = f"whsec_{secrets.token_urlsafe(32)}"
        encrypted = self.encrypt_signing_secret(raw_secret)
        row = await self._repo.create_webhook(
            session,
            webhook=Webhook(
                workspace_id=scope.workspace_id,
                created_by=scope.actor_id,
                url=safe_url,
                events=list(payload.events),
                signing_secret_encrypted=encrypted,
                is_active=True,
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="webhook.created",
                actor_user_id=scope.actor_id,
                resource_type="webhook",
                resource_id=row.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"workspace_id": str(scope.workspace_id), "events": list(payload.events)},
            ),
        )
        return WebhookCreateResponse(webhook=_map_webhook_out(row), signing_secret=raw_secret)

    async def list_webhooks(
        self, session: AsyncSession, *, scope: AccessScope
    ) -> WebhookListResponse:
        """List webhooks configured for `scope.workspace_id`."""
        rows = await self._repo.list_webhooks_scoped(session, scope=scope)
        return WebhookListResponse(items=[_map_webhook_out(r) for r in rows])

    async def update_webhook(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
        payload: WebhookUpdateRequest,
        ctx: RequestContext,
    ) -> WebhookOut:
        """Update webhook URL (re-validated against SSRF), events, or active flag."""
        row = await self._repo.get_webhook_scoped(session, scope=scope, webhook_id=webhook_id)
        if row is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy webhook.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if payload.url is not None:
            row.url = self._validate_url_or_raise(payload.url)
        if payload.events is not None:
            row.events = list(payload.events)
        if payload.is_active is not None:
            row.is_active = payload.is_active
        await session.flush()
        await session.refresh(row)
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="webhook.updated",
                actor_user_id=scope.actor_id,
                resource_type="webhook",
                resource_id=row.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"is_active": row.is_active},
            ),
        )
        return _map_webhook_out(row)

    async def delete_webhook(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Delete a workspace webhook."""
        row = await self._repo.get_webhook_scoped(session, scope=scope, webhook_id=webhook_id)
        if row is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy webhook.",
                message_key="RESOURCE_NOT_FOUND",
            )
        await self._repo.delete_webhook(session, webhook=row)
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="webhook.deleted",
                actor_user_id=scope.actor_id,
                resource_type="webhook",
                resource_id=webhook_id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"workspace_id": str(scope.workspace_id)},
            ),
        )

    async def send_test_webhook(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
    ) -> tuple[WebhookDeliveryOut, WebhookDispatchTask]:
        """Stage a `webhook.test` delivery for immediate dispatch by `worker-default`."""
        row = await self._repo.get_webhook_scoped(session, scope=scope, webhook_id=webhook_id)
        if row is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy webhook.",
                message_key="RESOURCE_NOT_FOUND",
            )
        event_id = uuid.uuid4()
        delivery = await self._repo.create_delivery(
            session,
            delivery=WebhookDelivery(
                webhook_id=row.id,
                workspace_id=row.workspace_id,
                event_type="webhook.test",
                event_id=event_id,
                payload_json={
                    "event": "webhook.test",
                    "event_id": str(event_id),
                    "workspace_id": str(row.workspace_id),
                    "timestamp": datetime.now(UTC).isoformat(),
                    "data": {"message": "AIDetector webhook connectivity test"},
                },
                attempt_no=1,
                status="pending",
            ),
        )
        return _map_delivery_out(delivery), WebhookDispatchTask(delivery_id=delivery.id)

    async def list_deliveries(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
        limit: int = 30,
        offset: int = 0,
    ) -> WebhookDeliveryListResponse:
        """List recent delivery attempts for a workspace webhook."""
        row = await self._repo.get_webhook_scoped(session, scope=scope, webhook_id=webhook_id)
        if row is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy webhook.",
                message_key="RESOURCE_NOT_FOUND",
            )
        items, total = await self._repo.list_deliveries_scoped(
            session, scope=scope, webhook_id=row.id, limit=limit, offset=offset
        )
        return WebhookDeliveryListResponse(items=[_map_delivery_out(d) for d in items], total=total)

    async def replay_delivery(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
        delivery_id: uuid.UUID,
    ) -> tuple[WebhookDeliveryOut, WebhookDispatchTask]:
        """Clone a historical webhook delivery for manual replay on `worker-default`."""
        orig = await self._repo.get_delivery_scoped(
            session, scope=scope, webhook_id=webhook_id, delivery_id=delivery_id
        )
        if orig is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy lịch sử giao hàng webhook.",
                message_key="RESOURCE_NOT_FOUND",
            )
        replay = await self._repo.create_delivery(
            session,
            delivery=WebhookDelivery(
                webhook_id=orig.webhook_id,
                workspace_id=orig.workspace_id,
                event_type=orig.event_type,
                event_id=uuid.uuid4(),
                payload_json=dict(orig.payload_json or {}),
                attempt_no=1,
                status="pending",
            ),
        )
        return _map_delivery_out(replay), WebhookDispatchTask(delivery_id=replay.id)

    async def stage_workspace_event_deliveries(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        event_type: str,
        data: dict[str, object],
    ) -> list[uuid.UUID]:
        """Stage outbound delivery rows for all active webhooks subscribed to `event_type`."""
        hooks = await self._repo.list_active_webhooks_for_event_system(
            session, workspace_id=workspace_id, event_type=event_type
        )
        delivery_ids: list[uuid.UUID] = []
        now_iso = datetime.now(UTC).isoformat()
        for hook in hooks:
            event_id = uuid.uuid4()
            delivery = await self._repo.create_delivery(
                session,
                delivery=WebhookDelivery(
                    webhook_id=hook.id,
                    workspace_id=workspace_id,
                    event_type=event_type,
                    event_id=event_id,
                    payload_json={
                        "event": event_type,
                        "event_id": str(event_id),
                        "workspace_id": str(workspace_id),
                        "timestamp": now_iso,
                        "data": data,
                    },
                    attempt_no=1,
                    status="pending",
                ),
            )
            delivery_ids.append(delivery.id)
        return delivery_ids

    def build_public_openapi_spec(self) -> dict[str, object]:
        """Return a clean OpenAPI 3.1 integration specification for Personal API Keys."""
        origin = self._settings.public_origin.rstrip("/")
        return {
            "openapi": "3.1.0",
            "info": {
                "title": "AIDetector v2 Public Integration API",
                "version": self._settings.app_version,
                "description": (
                    "Authenticate with `Authorization: Bearer ak_<prefix>_<secret>`. "
                    "Effective permissions are strictly the intersection of API key scopes "
                    "and the key owner's current workspace role."
                ),
            },
            "servers": [{"url": f"{origin}/api/v1"}],
            "components": {
                "securitySchemes": {
                    "ApiKeyBearer": {
                        "type": "http",
                        "scheme": "bearer",
                        "bearerFormat": "ak_<prefix>_<secret>",
                    }
                }
            },
            "security": [{"ApiKeyBearer": []}],
            "paths": {
                "/workspaces/{ws_id}/documents": {
                    "get": {
                        "summary": "List workspace documents (scope: documents:read)",
                        "responses": {"200": {"description": "Paginated documents"}},
                    }
                },
                "/documents/{doc_id}/versions/{vid}/analyses": {
                    "get": {
                        "summary": "List AI analysis runs for a version (scope: analyses:read)",
                        "responses": {"200": {"description": "AI analysis runs"}},
                    }
                },
                "/documents/{doc_id}/versions/{vid}/similarity": {
                    "get": {
                        "summary": "Get isolated similarity report (scope: similarity:read)",
                        "responses": {"200": {"description": "Similarity report"}},
                    }
                },
                "/workspaces/{ws_id}/review-queue": {
                    "get": {
                        "summary": "List review queue items (scope: reviews:read)",
                        "responses": {"200": {"description": "Review queue"}},
                    }
                },
                "/documents/{doc_id}/exports/pdf": {
                    "post": {
                        "summary": "Enqueue PDF+QR verification report (scope: exports:create)",
                        "responses": {"202": {"description": "Export artifact queued"}},
                    }
                },
                "/workspaces/{ws_id}/exports/tabular": {
                    "post": {
                        "summary": "Enqueue CSV/XLSX summary export (scope: exports:create)",
                        "responses": {"202": {"description": "Export artifact queued"}},
                    }
                },
            },
        }
