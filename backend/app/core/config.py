"""Application configuration with strict secret validation."""

import base64
import hashlib
import hmac
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_WEAK_PLACEHOLDERS = frozenset(
    {
        "changeme",
        "secret",
        "password",
        "replace-with-deepseek-api-key",
        "test",
        "123456",
    }
)
_MIN_JWT_SECRET_LEN = 32
_MIN_CREDENTIAL_LEN = 8


def _resolve_secrets_dir() -> str | None:
    """Return /run/secrets when mounted in Docker, otherwise None."""
    default_dir = Path("/run/secrets")
    return str(default_dir) if default_dir.is_dir() else None


def _default_worker_temp_dir() -> str:
    """Return a subdirectory inside the platform temp root for isolated job scratch."""
    return str(Path(tempfile.gettempdir()) / "aidetector-work")


class Settings(BaseSettings):
    """Typed runtime settings loaded from Docker secrets and environment."""

    model_config = SettingsConfigDict(
        env_file=None,
        case_sensitive=False,
        extra="ignore",
        secrets_dir=_resolve_secrets_dir(),
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    app_role: Literal["api", "worker"] = "api"
    app_version: str = "0.1.0"
    public_origin: str = "https://localhost"
    allowed_origins: list[str] = Field(default_factory=lambda: ["https://localhost"])

    # Database
    postgres_host: str = "postgres"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_db: str = "aidetector"
    postgres_user: str = "aidetector"
    db_password: SecretStr

    # Redis
    redis_host: str = "redis"
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_password: SecretStr

    # Auth / JWT (required for API; omitted on worker for least privilege)
    jwt_secret: SecretStr | None = None
    jwt_key_id: str = "k1"
    jwt_secret_prev: SecretStr | None = None
    jwt_prev_key_id: str | None = None
    jwt_issuer: str = "aidetector"
    jwt_audience: str = "aidetector-api"
    jwt_access_ttl_minutes: int = Field(default=15, ge=10, le=15)
    jwt_refresh_ttl_days: int = Field(default=14, ge=7, le=30)
    jwt_clock_skew_seconds: int = Field(default=10, ge=0, le=30)

    # Argon2id parameters (OWASP defaults for dev/prod; lowerable in test env)
    argon2_time_cost: int = Field(default=3, ge=1, le=10)
    argon2_memory_cost: int = Field(default=65536, ge=8192, le=524288)
    argon2_parallelism: int = Field(default=4, ge=1, le=16)

    # Auth rate limit & progressive lockout windows (seconds)
    auth_login_ip_limit: int = Field(default=10, ge=1, le=1000)
    auth_login_window_seconds: int = Field(default=900, ge=1, le=86400)
    auth_lockout_threshold: int = Field(default=5, ge=2, le=50)
    auth_lockout_base_seconds: int = Field(default=300, ge=1, le=86400)
    auth_register_ip_limit: int = Field(default=5, ge=1, le=1000)
    auth_refresh_ip_limit: int = Field(default=30, ge=1, le=1000)
    auth_reset_ip_limit: int = Field(default=10, ge=1, le=500)
    auth_reset_email_limit: int = Field(default=5, ge=1, le=100)
    auth_verify_resend_limit: int = Field(default=5, ge=1, le=100)
    auth_oauth_ip_limit: int = Field(default=30, ge=1, le=500)
    email_verification_ttl_hours: int = Field(default=24, ge=1, le=72)
    password_reset_ttl_minutes: int = Field(default=15, ge=5, le=60)
    avatar_max_bytes: int = Field(default=2_097_152, ge=10_240, le=5_242_880)

    # Workspaces & Invites (Phase 5)
    workspace_invite_email_ttl_days: int = Field(default=7, ge=1, le=30)
    workspace_invite_code_default_ttl_hours: int = Field(default=168, ge=1, le=720)
    workspace_invite_accept_limit: int = Field(default=10, ge=1, le=200)
    workspace_invite_accept_window_seconds: int = Field(default=900, ge=60, le=86400)
    workspace_cover_max_bytes: int = Field(default=2_097_152, ge=10_240, le=5_242_880)

    # Campaigns & Calendar (Phase 6)
    nginx_max_body_mb: int = Field(default=50, ge=1, le=200)
    default_max_upload_size_mb: int = Field(default=20, ge=1, le=100)
    calendar_max_range_days: int = Field(default=93, ge=7, le=366)

    # OAuth 2.0 PKCE (Google OIDC & Facebook Graph — optional in dev, backend-only secrets)
    oauth_google_client_id: str | None = None
    oauth_google_client_secret: SecretStr | None = None
    oauth_facebook_app_id: str | None = None
    oauth_facebook_app_secret: SecretStr | None = None
    oauth_redirect_uri_allowlist: list[str] = Field(default_factory=list)
    oauth_http_timeout_seconds: float = Field(default=10.0, gt=0.5, le=30.0)
    oauth_jwks_cache_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    oauth_tx_ttl_seconds: int = Field(default=600, ge=60, le=1800)

    # RustFS
    rustfs_internal_endpoint: str = "http://rustfs:9000"
    rustfs_public_endpoint: str = "https://localhost/storage"
    rustfs_region: str = "us-east-1"
    rustfs_bucket: str = "uploads"
    rustfs_app_access_key: SecretStr
    rustfs_app_secret_key: SecretStr
    presign_put_ttl_seconds: int = Field(default=300, ge=30, le=300)
    presign_get_ttl_seconds: int = Field(default=120, ge=15, le=120)
    file_ttl_days: int = Field(default=30, ge=1, le=365)
    file_pending_ttl_minutes: int = Field(default=60, ge=5, le=1440)
    user_max_files: int = Field(default=100, ge=1, le=10000)
    user_max_storage_bytes: int = Field(default=524_288_000, ge=1_048_576, le=10_737_418_240)
    files_presign_rate_limit: int = Field(default=20, ge=1, le=1000)
    files_rate_window_seconds: int = Field(default=600, ge=1, le=86400)

    # Analyses rate limits & daily quota (04-api-spec & 06-security-spec)
    analyses_create_rate_limit: int = Field(default=15, ge=1, le=1000)
    analyses_create_window_seconds: int = Field(default=600, ge=1, le=86400)
    analyses_daily_limit: int = Field(default=50, ge=1, le=10000)
    analyses_list_rate_limit: int = Field(default=60, ge=1, le=2000)
    analyses_get_rate_limit: int = Field(default=120, ge=1, le=5000)
    analyses_rerun_rate_limit: int = Field(default=10, ge=1, le=500)
    analyses_rerun_window_seconds: int = Field(default=600, ge=1, le=86400)
    campaign_batch_rerun_max_docs: int = Field(default=50, ge=1, le=200)

    # Similarity / plagiarism settings (Phase 10)
    similarity_algorithm_version: str = "1.0"
    similarity_rerun_rate_limit: int = Field(default=10, ge=1, le=500)
    similarity_rerun_window_seconds: int = Field(default=600, ge=1, le=86400)
    similarity_max_candidates: int = Field(default=20, ge=1, le=100)
    similarity_max_meta_candidates: int = Field(default=10, ge=1, le=50)
    reference_max_per_workspace: int = Field(default=500, ge=1, le=10000)

    # Review Queue, Annotations & Appeals (Phase 11)
    review_lock_ttl_minutes: int = Field(default=15, ge=1, le=120)
    max_appeals_per_review: int = Field(default=1, ge=1, le=5)
    appeal_max_attachments: int = Field(default=5, ge=1, le=10)
    appeal_attachment_max_bytes: int = Field(default=20_971_520, ge=1024, le=52_428_800)
    review_bulk_max_items: int = Field(default=50, ge=1, le=200)

    # Sharing, Exports, API Keys & Webhooks (Phase 12)
    pdf_qr_hmac_secret: SecretStr | None = None
    webhook_secret_key: SecretStr | None = None
    share_link_max_ttl_days: int = Field(default=90, ge=1, le=365)
    share_link_max_views: int = Field(default=1000, ge=1, le=10000)
    share_password_rate_limit: int = Field(default=5, ge=1, le=100)
    share_password_window_seconds: int = Field(default=900, ge=60, le=86400)
    export_ttl_hours: int = Field(default=24, ge=1, le=168)
    export_max_rows: int = Field(default=10_000, ge=100, le=50_000)
    api_key_max_ttl_days: int = Field(default=365, ge=1, le=730)
    api_key_rate_limit_per_minute: int = Field(default=120, ge=10, le=1000)
    webhook_max_per_workspace: int = Field(default=20, ge=1, le=100)
    webhook_max_attempts: int = Field(default=5, ge=1, le=10)
    webhook_connect_timeout_seconds: float = Field(default=3.0, gt=0.2, le=15.0)
    webhook_read_timeout_seconds: float = Field(default=10.0, gt=0.5, le=30.0)

    # Admin, Analytics, Audit & Dynamic System Settings (Phase 13)
    analytics_cache_ttl_seconds: int = Field(default=60, ge=5, le=600)
    settings_cache_ttl_seconds: int = Field(default=300, ge=10, le=3600)

    # Chatbot SSE limits (04-api-spec & 06-security-spec)
    chat_session_rate_limit: int = Field(default=20, ge=1, le=1000)
    chat_session_window_seconds: int = Field(default=600, ge=1, le=86400)
    chat_message_rate_limit: int = Field(default=10, ge=1, le=1000)
    chat_message_window_seconds: int = Field(default=60, ge=1, le=3600)
    chat_max_concurrent_streams_per_user: int = Field(default=2, ge=1, le=20)
    chat_heartbeat_interval_seconds: float = Field(default=15.0, gt=0.05, le=60.0)
    chat_stream_max_duration_seconds: float = Field(default=90.0, gt=0.2, le=300.0)
    chat_history_max_tokens: int = Field(default=2400, ge=100, le=16000)

    # DeepSeek
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    deepseek_api_key: SecretStr
    deepseek_timeout_seconds: float = Field(default=30.0, gt=0.5, le=120.0)
    deepseek_max_retries: int = Field(default=3, ge=0, le=6)
    deepseek_max_concurrency: int = Field(default=4, ge=1, le=32)
    deepseek_circuit_failure_threshold: int = Field(default=5, ge=2, le=20)
    deepseek_circuit_recovery_seconds: float = Field(default=60.0, gt=0.5, le=600.0)
    deepseek_daily_token_budget_per_user: int = Field(default=50_000, ge=500, le=5_000_000)
    algorithm_version: str = "2.0"

    # SMTP / Mailer (Mailpit in dev, TLS/STARTTLS in prod)
    smtp_host: str = "mailpit"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_use_tls: bool = False
    smtp_starttls: bool = False
    smtp_from_email: str = "no-reply@aidetector.local"
    smtp_from_name: str = "AIDetector"
    smtp_timeout_seconds: float = Field(default=10.0, gt=0.5, le=60.0)

    # HTTP middleware limits
    max_request_body_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    request_timeout_seconds: float = Field(default=30.0, gt=0.1, le=300.0)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Worker validation & extraction limits
    worker_temp_dir: str = Field(default_factory=_default_worker_temp_dir)
    worker_validate_timeout_seconds: float = Field(default=30.0, gt=0.1, le=120.0)
    worker_job_timeout_seconds: int = Field(default=60, ge=5, le=300)
    enable_ocr: bool = False
    ocr_timeout_seconds: float = Field(default=15.0, gt=0.5, le=60.0)

    # Image forensics limits (Phase 6)
    forensics_signal_timeout_seconds: float = Field(default=8.0, gt=0.1, le=60.0)
    forensics_total_timeout_seconds: float = Field(default=25.0, gt=0.5, le=120.0)
    forensics_max_working_dim: int = Field(default=2048, ge=256, le=4096)

    # Realtime SSE, Jobs & Notification Digest limits (Phase 8)
    sse_max_concurrent_connections_per_user: int = Field(default=3, ge=1, le=20)
    sse_heartbeat_interval_seconds: float = Field(default=15.0, gt=0.05, le=60.0)
    sse_stream_buffer_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    sse_stream_max_events: int = Field(default=500, ge=50, le=5000)
    sse_max_duration_seconds: float = Field(default=3600.0, gt=0.2, le=86400.0)
    job_stale_timeout_seconds: int = Field(default=300, ge=10, le=7200)
    job_retry_base_seconds: int = Field(default=30, ge=1, le=3600)
    large_file_bytes_threshold: int = Field(default=5_242_880, ge=1024, le=104_857_600)
    large_doc_word_threshold: int = Field(default=5000, ge=50, le=500_000)

    @field_validator("jwt_secret", "jwt_secret_prev")
    @classmethod
    def validate_jwt_secret(cls, value: SecretStr | None) -> SecretStr | None:
        """Enforce >= 256-bit (32-character minimum) non-trivial JWT signing key when provided."""
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        if len(raw) < _MIN_JWT_SECRET_LEN:
            raise ValueError(f"jwt_secret must be at least {_MIN_JWT_SECRET_LEN} characters long")
        if len(set(raw)) < 8:
            raise ValueError("jwt_secret has insufficient entropy")
        return SecretStr(raw)

    @field_validator(
        "db_password",
        "redis_password",
        "rustfs_app_access_key",
        "rustfs_app_secret_key",
        "deepseek_api_key",
    )
    @classmethod
    def validate_required_secret(cls, value: SecretStr) -> SecretStr:
        """Ensure required secrets are present and non-empty."""
        raw = value.get_secret_value().strip()
        if len(raw) < _MIN_CREDENTIAL_LEN:
            raise ValueError(f"secret must be at least {_MIN_CREDENTIAL_LEN} characters long")
        return SecretStr(raw)

    @model_validator(mode="after")
    def validate_role_and_production_guards(self) -> "Settings":
        """Require jwt_secret on API role and reject weak placeholders in production."""
        if self.app_role == "api" and self.jwt_secret is None:
            raise ValueError("jwt_secret is required when app_role='api'")
        if self.app_env != "prod":
            return self
        for name in (
            "db_password",
            "redis_password",
            "jwt_secret",
            "rustfs_app_secret_key",
            "deepseek_api_key",
        ):
            secret_val: SecretStr | None = getattr(self, name)
            if secret_val is None:
                continue
            raw = secret_val.get_secret_value().lower()
            if raw in _WEAK_PLACEHOLDERS or "placeholder" in raw:
                raise ValueError(f"{name} cannot use a placeholder value in production")
        if any(origin == "*" for origin in self.allowed_origins):
            raise ValueError("wildcard CORS origin is forbidden in production")
        if self.oauth_google_client_id:
            if (
                self.oauth_google_client_secret is None
                or "unconfigured" in self.oauth_google_client_secret.get_secret_value().lower()
                or "placeholder" in self.oauth_google_client_secret.get_secret_value().lower()
            ):
                raise ValueError(
                    "oauth_google_client_secret must be configured cleanly in production"
                )
        if self.oauth_facebook_app_id:
            if (
                self.oauth_facebook_app_secret is None
                or "unconfigured" in self.oauth_facebook_app_secret.get_secret_value().lower()
                or "placeholder" in self.oauth_facebook_app_secret.get_secret_value().lower()
            ):
                raise ValueError(
                    "oauth_facebook_app_secret must be configured cleanly in production"
                )
        return self

    def allowed_oauth_redirect_uris(self) -> tuple[str, ...]:
        """Return explicit redirect_uri allowlist or safe server-derived defaults."""
        if self.oauth_redirect_uri_allowlist:
            return tuple(u.strip() for u in self.oauth_redirect_uri_allowlist if u.strip())
        base = self.public_origin.rstrip("/")
        return (
            f"{base}/api/v1/auth/oauth/google/callback",
            f"{base}/api/v1/auth/oauth/facebook/callback",
        )

    def oauth_google_enabled(self) -> bool:
        """Return True when both Google OAuth client ID and non-placeholder secret exist."""
        if not self.oauth_google_client_id or self.oauth_google_client_secret is None:
            return False
        raw = self.oauth_google_client_secret.get_secret_value().strip().lower()
        return bool(raw) and "unconfigured" not in raw and raw not in _WEAK_PLACEHOLDERS

    def oauth_facebook_enabled(self) -> bool:
        """Return True when both Facebook app ID and non-placeholder secret exist."""
        if not self.oauth_facebook_app_id or self.oauth_facebook_app_secret is None:
            return False
        raw = self.oauth_facebook_app_secret.get_secret_value().strip().lower()
        return bool(raw) and "unconfigured" not in raw and raw not in _WEAK_PLACEHOLDERS

    def require_jwt_secret(self) -> str:
        """Return JWT signing key string, raising if accessed without jwt_secret."""
        if self.jwt_secret is None:
            raise RuntimeError("jwt_secret is not configured for this process")
        return self.jwt_secret.get_secret_value()

    def effective_pdf_qr_hmac_secret(self) -> str:
        """Return PDF QR HMAC secret (explicit in prod; deterministic dev/test derivation)."""
        if self.pdf_qr_hmac_secret is not None:
            raw = self.pdf_qr_hmac_secret.get_secret_value().strip()
            if raw:
                return raw
        if self.app_env == "prod":
            raise RuntimeError("pdf_qr_hmac_secret is required in production")
        base = self.db_password.get_secret_value().encode("utf-8")
        return hmac.new(base, b"aidetector:pdf_qr_hmac:v2", hashlib.sha256).hexdigest()

    def effective_webhook_fernet_key(self) -> bytes:
        """Return 32-byte urlsafe-base64 Fernet key for encrypting webhook signing secrets."""
        if self.webhook_secret_key is not None:
            raw = self.webhook_secret_key.get_secret_value().strip()
            if raw:
                digest = hashlib.sha256(raw.encode("utf-8")).digest()
                return base64.urlsafe_b64encode(digest)
        if self.app_env == "prod":
            raise RuntimeError("webhook_secret_key is required in production")
        base = self.db_password.get_secret_value().encode("utf-8")
        digest = hmac.new(base, b"aidetector:webhook_secret:v2", hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest)

    def build_database_url(self, *, database_override: str | None = None) -> str:
        """Assemble asyncpg SQLAlchemy DSN without storing raw credentials on self."""
        user = quote_plus(self.postgres_user)
        password = quote_plus(self.db_password.get_secret_value())
        db_name = database_override or self.postgres_db
        return (
            f"postgresql+asyncpg://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{db_name}"
        )

    def secret_values(self) -> tuple[str, ...]:
        """Return all configured secret strings for runtime log redaction."""
        values = [
            self.db_password.get_secret_value(),
            self.redis_password.get_secret_value(),
            self.rustfs_app_access_key.get_secret_value(),
            self.rustfs_app_secret_key.get_secret_value(),
            self.deepseek_api_key.get_secret_value(),
        ]
        if self.jwt_secret is not None:
            values.append(self.jwt_secret.get_secret_value())
        if self.jwt_secret_prev is not None:
            values.append(self.jwt_secret_prev.get_secret_value())
        if self.smtp_password is not None:
            values.append(self.smtp_password.get_secret_value())
        if self.oauth_google_client_secret is not None:
            raw = self.oauth_google_client_secret.get_secret_value().strip()
            if "unconfigured" not in raw.lower():
                values.append(raw)
        if self.oauth_facebook_app_secret is not None:
            raw = self.oauth_facebook_app_secret.get_secret_value().strip()
            if "unconfigured" not in raw.lower():
                values.append(raw)
        if self.pdf_qr_hmac_secret is not None:
            values.append(self.pdf_qr_hmac_secret.get_secret_value())
        if self.webhook_secret_key is not None:
            values.append(self.webhook_secret_key.get_secret_value())
        return tuple(values)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached validated application settings."""
    return Settings()
