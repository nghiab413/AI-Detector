"""FastAPI controller & HTTP security dependencies (keeps routes free of SQLAlchemy/services)."""

import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Annotated

from fastapi import Depends, Request, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.admin_analytics_controller import AdminAnalyticsController
from app.controllers.analysis_controller import AnalysisController
from app.controllers.auth_controller import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    REFRESH_COOKIE_NAME,
    AuthController,
)
from app.controllers.campaign_controller import CampaignController
from app.controllers.chat_controller import ChatController
from app.controllers.document_controller import DocumentController
from app.controllers.events_controller import EventsController
from app.controllers.file_controller import FileController
from app.controllers.health_controller import HealthController
from app.controllers.job_controller import JobController
from app.controllers.notification_controller import NotificationController
from app.controllers.oauth_controller import OAuthController
from app.controllers.profile_controller import ProfileController
from app.controllers.review_controller import ReviewController
from app.controllers.sharing_export_controller import SharingExportController
from app.controllers.similarity_controller import ReferenceController, SimilarityController
from app.controllers.workspace_controller import WorkspaceController
from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.i18n import (
    DEFAULT_LOCALE,
    normalize_locale,
    parse_accept_language,
    set_current_locale,
)
from app.core.policy import (
    AccessScope,
    Permission,
    ResourceContext,
    authorize,
)
from app.core.rate_limit import AuthRateLimiter
from app.core.security import PasswordService, TokenService, constant_time_equals
from app.db.session import get_db_session, get_session_factory
from app.models.user import User
from app.schemas.audit import AuditEventCreate
from app.services.admin_users import AdminUserService
from app.services.analyses import AnalysisService
from app.services.analytics import AnalyticsService
from app.services.appeals import AppealService
from app.services.audit import AuditService
from app.services.auth import AuthService, RequestContext
from app.services.campaigns import CampaignService
from app.services.chat import ChatService, ConcurrentStreamLimiter
from app.services.deepseek import DeepSeekClient, TokenBudgetTracker
from app.services.developer import API_KEY_PREFIX_TAG, DeveloperService
from app.services.documents import DocumentService
from app.services.exports import ExportService
from app.services.files import FileService
from app.services.jobs import JobService
from app.services.notifications import NotificationService
from app.services.oauth import OAuthService
from app.services.oauth_client import OAuthProviderClient
from app.services.profile import ProfileService
from app.services.queue import JobQueueService
from app.services.realtime import RealtimePublisher, SseConnectionLimiter
from app.services.references import ReferenceService
from app.services.reviews import ReviewService
from app.services.share_links import ShareLinkService
from app.services.similarity import SimilarityService
from app.services.storage import StorageService
from app.services.system_settings import SystemSettingsService
from app.services.workspace_access import WorkspaceAccessService
from app.services.workspaces import WorkspaceService

__all__ = [
    "CSRF_COOKIE_NAME",
    "CSRF_HEADER_NAME",
    "REFRESH_COOKIE_NAME",
    "AccessScope",
    "Permission",
    "RequestContext",
    "get_admin_analytics_controller",
    "get_analysis_controller",
    "get_auth_controller",
    "get_campaign_controller",
    "get_chat_controller",
    "get_current_user",
    "get_document_controller",
    "get_events_controller",
    "get_file_controller",
    "get_health_controller",
    "get_job_controller",
    "get_notification_controller",
    "get_oauth_controller",
    "get_profile_controller",
    "get_reference_controller",
    "get_request_context",
    "get_review_controller",
    "get_sharing_export_controller",
    "get_similarity_controller",
    "get_workspace_controller",
    "require",
    "verify_csrf",
]


def get_request_context(request: Request) -> RequestContext:
    """Extract trusted client IP (Nginx X-Real-IP), user-agent, and request_id."""
    real_ip = request.headers.get("X-Real-IP")
    client_host = request.client.host if request.client else None
    ip_address = real_ip.strip() if real_ip else client_host
    return RequestContext(
        ip_address=ip_address,
        user_agent=request.headers.get("User-Agent"),
        request_id=str(getattr(request.state, "request_id", "")) or None,
        locale=normalize_locale(getattr(request.state, "locale", DEFAULT_LOCALE)),
    )


def _build_auth_service(request: Request) -> AuthService:
    settings: Settings = request.app.state.settings
    passwords: PasswordService = request.app.state.password_service
    tokens: TokenService = request.app.state.token_service
    rate_limiter: AuthRateLimiter = request.app.state.auth_rate_limiter
    storage: StorageService = request.app.state.storage_service
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    return AuthService(
        settings=settings,
        passwords=passwords,
        tokens=tokens,
        rate_limiter=rate_limiter,
        audit=audit,
        storage=storage,
        queue=queue,
    )


def get_auth_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuthController:
    """Assemble AuthController with active request DB session."""
    settings: Settings = request.app.state.settings
    return AuthController(
        session=session,
        service=_build_auth_service(request),
        settings=settings,
    )


def _build_profile_service(request: Request) -> ProfileService:
    settings: Settings = request.app.state.settings
    passwords: PasswordService = request.app.state.password_service
    storage: StorageService = request.app.state.storage_service
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    return ProfileService(
        settings=settings,
        passwords=passwords,
        storage=storage,
        audit=audit,
        queue=queue,
    )


def get_profile_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ProfileController:
    """Assemble ProfileController with active request DB session."""
    return ProfileController(session=session, service=_build_profile_service(request))


def get_oauth_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> OAuthController:
    """Assemble OAuthController with active DB session, Redis tx store, and OAuth client."""
    settings: Settings = request.app.state.settings
    redis: Redis = request.app.state.redis
    rate_limiter: AuthRateLimiter = request.app.state.auth_rate_limiter
    oauth_client: OAuthProviderClient = request.app.state.oauth_client
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    oauth_service = OAuthService(
        settings=settings,
        redis=redis,
        rate_limiter=rate_limiter,
        client=oauth_client,
        auth_service=_build_auth_service(request),
        audit=audit,
    )
    return OAuthController(
        session=session,
        oauth_service=oauth_service,
        profile_service=_build_profile_service(request),
        settings=settings,
    )


def get_file_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> FileController:
    """Assemble FileController with active request DB session."""
    settings: Settings = request.app.state.settings
    storage: StorageService = request.app.state.storage_service
    rate_limiter: AuthRateLimiter = request.app.state.auth_rate_limiter
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    service = FileService(
        settings=settings,
        storage=storage,
        rate_limiter=rate_limiter,
        audit=audit,
        queue=queue,
    )
    return FileController(session=session, service=service)


def get_analysis_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AnalysisController:
    """Assemble AnalysisController with active request DB session."""
    settings: Settings = request.app.state.settings
    storage: StorageService = request.app.state.storage_service
    rate_limiter: AuthRateLimiter = request.app.state.auth_rate_limiter
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    redis_client = getattr(request.app.state, "redis", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    service = AnalysisService(
        settings=settings,
        storage=storage,
        rate_limiter=rate_limiter,
        audit=audit,
        queue=queue,
        redis=redis_client,
    )
    return AnalysisController(session=session, service=service)


def get_similarity_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> SimilarityController:
    """Assemble SimilarityController with active DB session, RustFS, rate-limit, Redis & queue."""
    settings: Settings = request.app.state.settings
    storage: StorageService = request.app.state.storage_service
    rate_limiter: AuthRateLimiter = request.app.state.auth_rate_limiter
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    redis_client = getattr(request.app.state, "redis", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    service = SimilarityService(
        settings=settings,
        storage=storage,
        audit=audit,
        rate_limiter=rate_limiter,
        queue=queue,
        redis=redis_client,
    )
    return SimilarityController(session=session, service=service)


def get_reference_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReferenceController:
    """Assemble ReferenceController with active DB session, RustFS, Redis & queue."""
    settings: Settings = request.app.state.settings
    storage: StorageService = request.app.state.storage_service
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    redis_client = getattr(request.app.state, "redis", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    service = ReferenceService(
        settings=settings,
        storage=storage,
        audit=audit,
        queue=queue,
        redis=redis_client,
    )
    return ReferenceController(session=session, service=service)


def _get_db_session_factory(
    request: Request,
) -> Callable[[], AbstractAsyncContextManager[AsyncSession]]:
    override: Callable[[], AbstractAsyncContextManager[AsyncSession]] | None = getattr(
        request.app.state, "db_session_factory", None
    )
    if override is not None:
        return override
    return get_session_factory()


def get_chat_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ChatController:
    """Assemble ChatController with active DB session and SSE session factory."""
    settings: Settings = request.app.state.settings
    rate_limiter: AuthRateLimiter = request.app.state.auth_rate_limiter
    stream_limiter: ConcurrentStreamLimiter = request.app.state.chat_stream_limiter
    deepseek_client: DeepSeekClient = request.app.state.deepseek_client
    budget_tracker: TokenBudgetTracker | None = getattr(
        request.app.state, "deepseek_budget_tracker", None
    )
    service = ChatService(
        settings=settings,
        rate_limiter=rate_limiter,
        stream_limiter=stream_limiter,
        deepseek_client=deepseek_client,
        budget_tracker=budget_tracker,
    )
    return ChatController(
        session=session,
        service=service,
        session_factory=_get_db_session_factory(request),
    )


def get_workspace_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> WorkspaceController:
    """Assemble WorkspaceController with active request DB session, storage, & queue."""
    settings: Settings = request.app.state.settings
    rate_limiter: AuthRateLimiter = request.app.state.auth_rate_limiter
    storage: StorageService = request.app.state.storage_service
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    redis_client: Redis | None = getattr(request.app.state, "redis", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    service = WorkspaceService(
        settings=settings,
        rate_limiter=rate_limiter,
        audit=audit,
        storage=storage,
        queue=queue,
        redis=redis_client,
    )
    return WorkspaceController(session=session, service=service)


def get_campaign_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> CampaignController:
    """Assemble CampaignController with active DB session, audit logger, and queue."""
    settings: Settings = request.app.state.settings
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    service = CampaignService(
        settings=settings,
        audit=audit,
        queue=queue,
    )
    return CampaignController(session=session, service=service)


def get_document_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> DocumentController:
    """Assemble DocumentController with active DB session, RustFS storage, Redis & queue."""
    settings: Settings = request.app.state.settings
    storage: StorageService = request.app.state.storage_service
    redis: Redis | None = getattr(request.app.state, "redis", None)
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    service = DocumentService(
        settings=settings,
        storage=storage,
        audit=audit,
        queue=queue,
        redis=redis,
    )
    return DocumentController(session=session, service=service)


def get_job_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> JobController:
    """Assemble JobController for /jobs and manual document scans."""
    settings: Settings = request.app.state.settings
    redis: Redis | None = getattr(request.app.state, "redis", None)
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    realtime: RealtimePublisher | None = getattr(request.app.state, "realtime_publisher", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    service = JobService(
        settings=settings,
        queue=queue,
        redis=redis,
        audit=audit,
        realtime=realtime,
    )
    return JobController(session=session, service=service)


def get_notification_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> NotificationController:
    """Assemble NotificationController for inbox, read/read-all & prefs."""
    settings: Settings = request.app.state.settings
    redis: Redis | None = getattr(request.app.state, "redis", None)
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    realtime: RealtimePublisher | None = getattr(request.app.state, "realtime_publisher", None)
    service = NotificationService(
        settings=settings,
        queue=queue,
        redis=redis,
        realtime=realtime,
    )
    return NotificationController(session=session, service=service)


def get_review_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReviewController:
    """Assemble ReviewController with ReviewService, AppealService, Storage, SSE & Queue."""
    settings: Settings = request.app.state.settings
    storage: StorageService = request.app.state.storage_service
    redis: Redis | None = getattr(request.app.state, "redis", None)
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    realtime: RealtimePublisher | None = getattr(request.app.state, "realtime_publisher", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    notifications = NotificationService(
        settings=settings,
        queue=queue,
        redis=redis,
        realtime=realtime,
    )
    reviews = ReviewService(
        settings=settings,
        audit=audit,
        notifications=notifications,
        realtime=realtime,
    )
    appeals = AppealService(
        settings=settings,
        storage=storage,
        audit=audit,
        notifications=notifications,
    )
    return ReviewController(
        session=session,
        reviews=reviews,
        appeals=appeals,
        notifications=notifications,
        realtime=realtime,
        queue=queue,
        developer=_build_developer_service(request),
    )


def get_events_controller(request: Request) -> EventsController:
    """Assemble EventsController cleanly without holding a DB session during SSE."""
    settings: Settings = request.app.state.settings
    publisher: RealtimePublisher = request.app.state.realtime_publisher
    limiter: SseConnectionLimiter = request.app.state.sse_connection_limiter
    return EventsController(settings=settings, publisher=publisher, limiter=limiter)


def get_health_controller(request: Request) -> HealthController:
    """Assemble HealthController from app state."""
    settings: Settings | None = getattr(request.app.state, "settings", None)
    return HealthController(settings=settings)


def _build_developer_service(request: Request) -> DeveloperService:
    settings: Settings = request.app.state.settings
    redis_client: Redis | None = getattr(request.app.state, "redis", None)
    dns_resolver = getattr(request.app.state, "webhook_dns_resolver", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    return DeveloperService(
        settings=settings,
        audit=audit,
        redis=redis_client,
        dns_resolver=dns_resolver,
    )


def get_sharing_export_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> SharingExportController:
    """Assemble SharingExportController for Phase 12 sharing, export, API keys & webhooks."""
    settings: Settings = request.app.state.settings
    passwords: PasswordService = request.app.state.password_service
    storage: StorageService = request.app.state.storage_service
    redis_client: Redis | None = getattr(request.app.state, "redis", None)
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    share_links = ShareLinkService(
        settings=settings,
        passwords=passwords,
        audit=audit,
        redis=redis_client,
    )
    exports = ExportService(
        settings=settings,
        storage=storage,
        audit=audit,
    )
    developer = _build_developer_service(request)
    return SharingExportController(
        session=session,
        share_links=share_links,
        exports=exports,
        developer=developer,
        queue=queue,
    )


def get_admin_analytics_controller(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AdminAnalyticsController:
    """Assemble AdminAnalyticsController for Phase 13 analytics, audit, settings & users."""
    settings: Settings = request.app.state.settings
    redis_client: Redis | None = getattr(request.app.state, "redis", None)
    realtime: RealtimePublisher | None = getattr(request.app.state, "realtime_publisher", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    analytics = AnalyticsService(settings=settings, redis=redis_client)
    sys_settings = SystemSettingsService(settings=settings, audit=audit, redis=redis_client)
    admin_users = AdminUserService(audit=audit)
    return AdminAnalyticsController(
        session=session,
        analytics=analytics,
        audit=audit,
        system_settings=sys_settings,
        admin_users=admin_users,
        realtime=realtime,
    )


def verify_csrf(request: Request) -> None:
    """Enforce Origin/Sec-Fetch-Site and double-submit CSRF token on cookie endpoints."""
    settings: Settings = request.app.state.settings

    origin = request.headers.get("Origin")
    if origin is not None and origin not in settings.allowed_origins:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="CSRF_FAILED",
            message="Kiểm tra CSRF thất bại.",
        )

    sec_fetch_site = request.headers.get("Sec-Fetch-Site")
    if sec_fetch_site is not None and sec_fetch_site not in ("same-origin", "none"):
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="CSRF_FAILED",
            message="Kiểm tra CSRF thất bại.",
        )

    cookie_csrf = request.cookies.get(CSRF_COOKIE_NAME)
    header_csrf = request.headers.get(CSRF_HEADER_NAME)
    if not cookie_csrf or not header_csrf or not constant_time_equals(cookie_csrf, header_csrf):
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="CSRF_FAILED",
            message="Thiếu hoặc sai mã CSRF.",
        )


async def get_current_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    """Authenticate Bearer JWT or Personal API Key (`ak_...`) and load active user."""
    auth_header = request.headers.get("Authorization", "")
    scheme, _, token = auth_header.partition(" ")
    raw_token = token.strip()
    if scheme.lower() != "bearer" or not raw_token:
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_TOKEN_INVALID",
            message="Thiếu hoặc sai thông tin xác thực.",
        )

    if raw_token.startswith(API_KEY_PREFIX_TAG):
        dev_service = _build_developer_service(request)
        auth_key = await dev_service.authenticate_api_key(session, raw_key=raw_token)
        await session.commit()
        user = auth_key.user
        request.state.api_key_permissions = auth_key.allowed_permissions
        request.state.api_key_id = auth_key.api_key_id
        request.state.token_expires_at = None
    else:
        token_service: TokenService = request.app.state.token_service
        try:
            claims = token_service.verify_access_token(raw_token)
        except ValueError as exc:
            code = "AUTH_TOKEN_EXPIRED" if str(exc) == "TOKEN_EXPIRED" else "AUTH_TOKEN_INVALID"
            raise AppError(
                status_code=status.HTTP_401_UNAUTHORIZED,
                code=code,
                message="Token xác thực không hợp lệ hoặc đã hết hạn.",
            ) from exc

        auth_service = _build_auth_service(request)
        user = await auth_service.get_active_user(session, user_id=claims.user_id)
        request.state.api_key_permissions = None
        request.state.api_key_id = None
        request.state.token_expires_at = claims.expires_at

    if not request.headers.get("Accept-Language"):
        resolved = normalize_locale(user.locale)
        request.state.locale = resolved
        set_current_locale(resolved)
    else:
        header_locale = parse_accept_language(
            request.headers.get("Accept-Language"),
            default=user.locale,
        )
        request.state.locale = header_locale
        set_current_locale(header_locale)
    return user


def require(
    permission: Permission,
    *,
    workspace_id_param: str | None = None,
    campaign_id_param: str | None = None,
    document_id_param: str | None = None,
    appeal_id_param: str | None = None,
    note_id_param: str | None = None,
    export_id_param: str | None = None,
) -> Callable[..., Awaitable[AccessScope]]:
    """Build a FastAPI RBAC dependency enforcing `permission` (deny-by-default)."""

    async def _enforce_permission(
        request: Request,
        current_user: Annotated[User, Depends(get_current_user)],
        session: Annotated[AsyncSession, Depends(get_db_session)],
    ) -> AccessScope:
        ws_id: uuid.UUID | None = None
        if workspace_id_param is not None:
            raw_ws = request.path_params.get(workspace_id_param) or request.query_params.get(
                workspace_id_param
            )
            if raw_ws is not None:
                try:
                    ws_id = uuid.UUID(str(raw_ws))
                except ValueError as exc:
                    raise AppError(
                        status_code=status.HTTP_404_NOT_FOUND,
                        code="RESOURCE_NOT_FOUND",
                        message="Không tìm thấy tài nguyên.",
                    ) from exc

        access_svc = WorkspaceAccessService()
        if ws_id is None and campaign_id_param is not None:
            raw_cid = request.path_params.get(campaign_id_param)
            try:
                cid = uuid.UUID(str(raw_cid))
            except (TypeError, ValueError) as exc:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy tài nguyên.",
                ) from exc
            ws_id = await access_svc.resolve_campaign_workspace_id(session, campaign_id=cid)
            if ws_id is None:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy tài nguyên.",
                )

        if ws_id is None and document_id_param is not None:
            raw_did = request.path_params.get(document_id_param)
            try:
                did = uuid.UUID(str(raw_did))
            except (TypeError, ValueError) as exc:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy tài nguyên.",
                ) from exc
            ws_id = await access_svc.resolve_document_workspace_id(session, document_id=did)
            if ws_id is None:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy tài nguyên.",
                )

        if ws_id is None and appeal_id_param is not None:
            raw_aid = request.path_params.get(appeal_id_param)
            try:
                aid = uuid.UUID(str(raw_aid))
            except (TypeError, ValueError) as exc:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy tài nguyên.",
                ) from exc
            ws_id = await access_svc.resolve_appeal_workspace_id(session, appeal_id=aid)
            if ws_id is None:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy tài nguyên.",
                )

        if ws_id is None and note_id_param is not None:
            raw_nid = request.path_params.get(note_id_param)
            try:
                nid = uuid.UUID(str(raw_nid))
            except (TypeError, ValueError) as exc:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy tài nguyên.",
                ) from exc
            ws_id = await access_svc.resolve_note_workspace_id(session, note_id=nid)
            if ws_id is None:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy tài nguyên.",
                )

        if ws_id is None and export_id_param is not None:
            raw_eid = request.path_params.get(export_id_param)
            try:
                eid = uuid.UUID(str(raw_eid))
            except (TypeError, ValueError) as exc:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy tài nguyên.",
                ) from exc
            ws_id = await access_svc.resolve_export_workspace_id(session, export_id=eid)
            if ws_id is None:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy tài nguyên.",
                )

        actor = await access_svc.resolve_actor_context(
            session, user=current_user, workspace_id=ws_id
        )
        is_sub_content = permission in (
            Permission.DOCUMENT_READ,
            Permission.ANALYSIS_READ,
            Permission.SIMILARITY_READ,
        )
        decision = authorize(
            actor,
            permission,
            ResourceContext(workspace_id=ws_id, is_submission_content=is_sub_content),
        )
        api_key_perms: frozenset[Permission] | None = getattr(
            request.state, "api_key_permissions", None
        )
        if api_key_perms is not None and permission not in api_key_perms:
            raise AppError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="API_KEY_SCOPE_INSUFFICIENT",
                message="API key không có đủ phạm vi quyền (scope) cho thao tác này.",
                message_key="API_KEY_SCOPE_INSUFFICIENT",
            )
        if decision.audit_required:
            settings: Settings = request.app.state.settings
            audit_svc = AuditService(ip_hash_salt=settings.require_jwt_secret())
            ctx = get_request_context(request)
            await audit_svc.record(
                session,
                AuditEventCreate(
                    actor_user_id=current_user.id,
                    workspace_id=ws_id,
                    event_type=decision.audit_action or "admin.submission_content_read",
                    resource_type="submission",
                    outcome="success",
                    request_id=ctx.request_id,
                    ip_address=ctx.ip_address,
                    metadata={
                        "permission": permission.value,
                        "path": request.url.path,
                        "method": request.method,
                    },
                ),
            )
            await session.commit()
        return decision.scope

    _enforce_permission._required_permission = permission  # type: ignore[attr-defined]
    return _enforce_permission
