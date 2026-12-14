"""Pydantic v2 schemas for Phase 12 Share Links, Exports, Verify QR, API Keys & Webhooks."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.document import SubmissionStatusLiteral

ExportTypeLiteral = Literal["pdf_report", "csv_summary", "xlsx_summary", "evidence_zip"]
ExportStatusLiteral = Literal["queued", "running", "completed", "failed"]
TabularFormatLiteral = Literal["csv", "xlsx", "evidence_zip"]
WebhookDeliveryStatusLiteral = Literal["pending", "delivered", "retrying", "failed"]

ApiKeyScopeLiteral = Literal[
    "documents:read",
    "documents:write",
    "analyses:read",
    "similarity:read",
    "reviews:read",
    "exports:create",
]

WebhookEventLiteral = Literal[
    "submission.created",
    "analysis.completed",
    "analysis.failed",
    "similarity.completed",
    "submission.flagged",
    "review.decided",
    "appeal.created",
    "appeal.resolved",
    "webhook.test",
]

ALLOWED_API_KEY_SCOPES: frozenset[str] = frozenset(
    {
        "documents:read",
        "documents:write",
        "analyses:read",
        "similarity:read",
        "reviews:read",
        "exports:create",
    }
)

ALLOWED_WEBHOOK_EVENTS: frozenset[str] = frozenset(
    {
        "submission.created",
        "analysis.completed",
        "analysis.failed",
        "similarity.completed",
        "submission.flagged",
        "review.decided",
        "appeal.created",
        "appeal.resolved",
    }
)


# --- Share Links ---


class ShareLinkCreateRequest(BaseModel):
    """Create a secure public report share link."""

    model_config = ConfigDict(extra="forbid")

    document_version_id: uuid.UUID | None = None
    expires_in_days: int = Field(default=7, ge=1, le=90)
    password: str | None = Field(default=None, min_length=6, max_length=128)
    max_views: int | None = Field(default=None, ge=1, le=1000)
    anonymize_author: bool = True
    include_similarity: bool = True


class ShareLinkOut(BaseModel):
    """Metadata for a persisted share link (never returns raw token or password)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    document_id: uuid.UUID
    document_version_id: uuid.UUID | None = None
    created_by: uuid.UUID
    has_password: bool
    anonymize_author: bool
    include_similarity: bool
    max_views: int | None = None
    view_count: int
    expires_at: datetime
    revoked_at: datetime | None = None
    created_at: datetime


class ShareLinkCreateResponse(BaseModel):
    """One-time creation response returning the full share URL and raw token once."""

    model_config = ConfigDict(extra="forbid")

    share_link: ShareLinkOut
    token: str
    share_url: str


class ShareLinkListResponse(BaseModel):
    """List of share links configured on a document."""

    model_config = ConfigDict(extra="forbid")

    items: list[ShareLinkOut]


class PublicReportAccessRequest(BaseModel):
    """Password submission for unlocking a password-protected public report link."""

    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=128)


class PublicReportSignalOut(BaseModel):
    """Allowlisted public AI signal summary (zero internal paths or sensitive EXIF)."""

    model_config = ConfigDict(extra="forbid")

    code: str
    label: str
    score: float | None = None
    severity: str


class PublicReportDataOut(BaseModel):
    """Strict allowlist payload for `/r/{token}` public report viewer."""

    model_config = ConfigDict(extra="forbid")

    document_ref: str
    title: str
    author_display: str | None = None
    anonymized: bool
    submission_status: SubmissionStatusLiteral
    ai_probability: float | None = None
    ai_confidence: float | None = None
    ai_verdict_level: str | None = None
    ai_explanation: str | None = None
    signals: list[PublicReportSignalOut] = Field(default_factory=list)
    similarity_score: float | None = None
    similarity_included: bool
    disclaimer: str
    exported_at: datetime


class PublicReportResponse(BaseModel):
    """Response from `GET`/`POST /public/reports/{token}`."""

    model_config = ConfigDict(extra="forbid")

    password_required: bool = False
    expires_at: datetime
    remaining_views: int | None = None
    report: PublicReportDataOut | None = None


# --- Exports & Public Verify ---


class PdfExportCreateRequest(BaseModel):
    """Trigger asynchronous PDF+QR report generation on `worker-default`."""

    model_config = ConfigDict(extra="forbid")

    document_version_id: uuid.UUID | None = None
    anonymize_author: bool = False
    include_similarity: bool = True
    locale: Literal["vi", "en"] = "vi"


class TabularExportCreateRequest(BaseModel):
    """Trigger asynchronous CSV/XLSX summary export on `worker-default`."""

    model_config = ConfigDict(extra="forbid")

    format: TabularFormatLiteral = "csv"
    campaign_id: uuid.UUID | None = None
    status: SubmissionStatusLiteral | None = None
    locale: Literal["vi", "en"] = "vi"


class ExportArtifactOut(BaseModel):
    """Status and metadata for an export artifact (never exposes internal object_key)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    created_by: uuid.UUID
    job_id: uuid.UUID | None = None
    export_type: ExportTypeLiteral
    resource_id: uuid.UUID
    status: ExportStatusLiteral
    filename: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None
    verify_code: str | None = None
    verify_url: str | None = None
    error_code: str | None = None
    expires_at: datetime
    created_at: datetime


class ExportDownloadResponse(BaseModel):
    """Short-lived presigned GET download URL for a completed export artifact."""

    model_config = ConfigDict(extra="forbid")

    export_id: uuid.UUID
    filename: str
    download_url: str
    expires_at: datetime


class PublicVerifyResponse(BaseModel):
    """Minimal public verification metadata for `/verify/{code}` (no document content)."""

    model_config = ConfigDict(extra="forbid")

    valid: bool
    status: Literal["valid", "expired", "invalid"]
    verify_code: str
    document_ref_short: str | None = None
    exported_at: datetime | None = None
    expires_at: datetime | None = None
    ai_probability: float | None = None
    similarity_score: float | None = None
    pdf_sha256: str | None = None


# --- Personal API Keys ---


class ApiKeyCreateRequest(BaseModel):
    """Create a scoped personal API key (`Bearer ak_...`)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    scopes: list[ApiKeyScopeLiteral] = Field(min_length=1, max_length=10)
    expires_in_days: int = Field(default=90, ge=1, le=365)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        """Trim null bytes and whitespace."""
        cleaned = value.replace("\x00", "").strip()
        if len(cleaned) < 2:
            raise ValueError("Tên API key tối thiểu 2 ký tự.")
        return cleaned

    @field_validator("scopes")
    @classmethod
    def dedupe_scopes(cls, value: list[ApiKeyScopeLiteral]) -> list[ApiKeyScopeLiteral]:
        """Deduplicate scopes preserving order."""
        return list(dict.fromkeys(value))


class ApiKeyOut(BaseModel):
    """Persisted API key summary (exposes only prefix, never hash or secret)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    name: str
    key_prefix: str
    scopes: list[str]
    expires_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    created_at: datetime


class ApiKeyCreateResponse(BaseModel):
    """One-time creation response containing the raw `ak_...` key once."""

    model_config = ConfigDict(extra="forbid")

    api_key: ApiKeyOut
    raw_key: str


class ApiKeyListResponse(BaseModel):
    """List of caller's personal API keys."""

    model_config = ConfigDict(extra="forbid")

    items: list[ApiKeyOut]


# --- Webhooks ---


class WebhookCreateRequest(BaseModel):
    """Register an HTTPS webhook endpoint on a workspace (validated against SSRF)."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=12, max_length=2048)
    events: list[WebhookEventLiteral] = Field(min_length=1, max_length=16)

    @field_validator("events")
    @classmethod
    def validate_events(cls, value: list[WebhookEventLiteral]) -> list[WebhookEventLiteral]:
        """Reject `webhook.test` as a subscription event and deduplicate."""
        cleaned: list[WebhookEventLiteral] = [
            ev for ev in dict.fromkeys(value) if ev != "webhook.test"
        ]
        if not cleaned:
            raise ValueError("Phải chọn ít nhất một sự kiện hợp lệ.")
        return cleaned


class WebhookUpdateRequest(BaseModel):
    """Update webhook URL, subscribed events, or active state."""

    model_config = ConfigDict(extra="forbid")

    url: str | None = Field(default=None, min_length=12, max_length=2048)
    events: list[WebhookEventLiteral] | None = Field(default=None, min_length=1, max_length=16)
    is_active: bool | None = None

    @field_validator("events")
    @classmethod
    def validate_events(
        cls, value: list[WebhookEventLiteral] | None
    ) -> list[WebhookEventLiteral] | None:
        """Filter out test event and deduplicate when provided."""
        if value is None:
            return None
        cleaned: list[WebhookEventLiteral] = [
            ev for ev in dict.fromkeys(value) if ev != "webhook.test"
        ]
        if not cleaned:
            raise ValueError("Phải chọn ít nhất một sự kiện hợp lệ.")
        return cleaned


class WebhookOut(BaseModel):
    """Persisted webhook subscription DTO (never exposes signing secret)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    url: str
    events: list[str]
    is_active: bool
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class WebhookCreateResponse(BaseModel):
    """One-time creation response exposing the HMAC signing secret once."""

    model_config = ConfigDict(extra="forbid")

    webhook: WebhookOut
    signing_secret: str


class WebhookListResponse(BaseModel):
    """List of workspace webhooks."""

    model_config = ConfigDict(extra="forbid")

    items: list[WebhookOut]


class WebhookDeliveryOut(BaseModel):
    """Webhook delivery attempt log record."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    webhook_id: uuid.UUID
    event_type: str
    event_id: uuid.UUID
    attempt_no: int
    status: WebhookDeliveryStatusLiteral
    http_status: int | None = None
    response_snippet: str | None = None
    error_reason: str | None = None
    next_retry_at: datetime | None = None
    delivered_at: datetime | None = None
    created_at: datetime


class WebhookDeliveryListResponse(BaseModel):
    """Paginated delivery history for a webhook."""

    model_config = ConfigDict(extra="forbid")

    items: list[WebhookDeliveryOut]
    total: int
