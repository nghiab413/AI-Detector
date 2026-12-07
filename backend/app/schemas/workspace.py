"""Pydantic v2 schemas for Workspaces, Members, Ownership Transfer, Invites & Cover."""

import re
import uuid
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

WorkspaceType = Literal["class", "department", "team"]
WorkspaceRoleLiteral = Literal["reviewer", "author", "member", "guest"]
InviteTypeLiteral = Literal["email", "code"]

_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,78}[a-z0-9])?$")
_RESERVED_SLUGS: frozenset[str] = frozenset(
    {
        "admin",
        "api",
        "auth",
        "public",
        "r",
        "verify",
        "storage",
        "settings",
        "dashboard",
        "calendar",
        "documents",
        "upload",
        "login",
        "register",
        "oauth",
        "workspaces",
        "developer",
        "analytics",
        "review-queue",
        "forbidden",
    }
)


def _reject_null_byte(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Null bytes are not allowed.")
    return value


def _clean_text(value: str, *, max_len: int) -> str:
    _reject_null_byte(value)
    cleaned = " ".join(value.strip().split())
    return cleaned[:max_len]


def normalize_slug(raw: str) -> str:
    """Validate explicit workspace slug syntax and reject reserved system prefixes."""
    _reject_null_byte(raw)
    slug = raw.strip().lower()
    if not _SLUG_RE.match(slug) or "--" in slug:
        raise ValueError("Slug phải dài 3-80 ký tự (chữ thường a-z, số 0-9, gạch nối đơn).")
    if slug in _RESERVED_SLUGS:
        raise ValueError("Slug nằm trong danh sách đường dẫn hệ thống.")
    return slug


def normalize_invite_code(raw: str) -> str:
    """Normalize invite code input (strip spaces/hyphens, uppercase) for deterministic hashing."""
    _reject_null_byte(raw)
    cleaned = re.sub(r"[\s-]+", "", raw.strip()).upper()
    if len(cleaned) < 6 or len(cleaned) > 32 or not cleaned.isalnum():
        raise ValueError("Định dạng mã mời không hợp lệ.")
    return cleaned


class WorkspaceCreateRequest(BaseModel):
    """Input schema for `POST /api/v1/workspaces`."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    slug: str | None = Field(default=None, min_length=3, max_length=80)
    workspace_type: WorkspaceType = "team"
    description: str | None = Field(default=None, max_length=1000)
    timezone: str = Field(default="Asia/Ho_Chi_Minh", min_length=1, max_length=64)
    allow_cross_workspace_matching: bool = False
    default_ai_flag_threshold: int = Field(default=70, ge=0, le=100)
    default_similarity_flag_threshold: int = Field(default=40, ge=0, le=100)
    retention_days: int = Field(default=30, ge=7, le=90)

    @field_validator("name", mode="after")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """Trim and validate workspace display name."""
        cleaned = _clean_text(value, max_len=120)
        if len(cleaned) < 2:
            raise ValueError("Tên không gian làm việc phải có ít nhất 2 ký tự.")
        return cleaned

    @field_validator("slug", mode="after")
    @classmethod
    def validate_slug(cls, value: str | None) -> str | None:
        """Validate explicit slug format and reserved routes."""
        if value is None or not value.strip():
            return None
        return normalize_slug(value)

    @field_validator("description", mode="after")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        """Trim optional workspace description without null bytes."""
        if value is None:
            return None
        _reject_null_byte(value)
        cleaned = value.strip()
        return cleaned[:1000] if cleaned else None

    @field_validator("timezone", mode="after")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        """Validate strict IANA timezone identifier."""
        _reject_null_byte(value)
        cleaned = value.strip()
        try:
            ZoneInfo(cleaned)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Invalid IANA timezone identifier.") from exc
        return cleaned


class WorkspaceUpdateRequest(BaseModel):
    """Input schema for `PATCH /api/v1/workspaces/{ws_id}`."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    workspace_type: WorkspaceType | None = None
    description: str | None = Field(default=None, max_length=1000)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    allow_cross_workspace_matching: bool | None = None
    default_ai_flag_threshold: int | None = Field(default=None, ge=0, le=100)
    default_similarity_flag_threshold: int | None = Field(default=None, ge=0, le=100)
    retention_days: int | None = Field(default=None, ge=7, le=90)

    @field_validator("name", mode="after")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        """Trim and validate workspace display name when provided."""
        if value is None:
            return None
        cleaned = _clean_text(value, max_len=120)
        if len(cleaned) < 2:
            raise ValueError("Tên không gian làm việc phải có ít nhất 2 ký tự.")
        return cleaned

    @field_validator("description", mode="after")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        """Trim optional workspace description when provided."""
        if value is None:
            return None
        _reject_null_byte(value)
        cleaned = value.strip()
        return cleaned[:1000] if cleaned else None

    @field_validator("timezone", mode="after")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        """Validate strict IANA timezone identifier when provided."""
        if value is None:
            return None
        _reject_null_byte(value)
        cleaned = value.strip()
        try:
            ZoneInfo(cleaned)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Invalid IANA timezone identifier.") from exc
        return cleaned


class WorkspaceSummaryOut(BaseModel):
    """Workspace detail DTO returned to authenticated members."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    name: str
    slug: str
    workspace_type: WorkspaceType
    description: str | None = None
    timezone: str
    cover_url: str | None = None
    allow_cross_workspace_matching: bool
    default_ai_flag_threshold: int
    default_similarity_flag_threshold: int
    retention_days: int
    my_role: WorkspaceRoleLiteral
    my_is_owner: bool
    member_count: int
    created_at: datetime
    updated_at: datetime


class WorkspaceListResponse(BaseModel):
    """List of active workspaces visible to the caller."""

    model_config = ConfigDict(extra="forbid")

    items: list[WorkspaceSummaryOut]


class CoverInitRequest(BaseModel):
    """Request schema to initialize presigned PUT upload for workspace cover."""

    model_config = ConfigDict(extra="forbid")

    content_type: Literal["image/jpeg", "image/png", "image/webp"]
    size_bytes: int = Field(ge=100, le=2_097_152)


class CoverInitResponse(BaseModel):
    """Presigned upload instructions for workspace cover direct-to-RustFS upload."""

    model_config = ConfigDict(extra="forbid")

    object_key: str
    upload_url: str
    method: Literal["PUT"] = "PUT"
    headers: dict[str, str]
    expires_at: datetime


class CoverCompleteRequest(BaseModel):
    """Request schema confirming raw cover upload completion in RustFS."""

    model_config = ConfigDict(extra="forbid")

    object_key: str = Field(min_length=12, max_length=320)

    @field_validator("object_key", mode="after")
    @classmethod
    def clean_key(cls, value: str) -> str:
        """Reject null bytes in storage key."""
        return _reject_null_byte(value).strip()


class WorkspaceMemberOut(BaseModel):
    """Workspace membership entry DTO."""

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    email: EmailStr
    display_name: str | None = None
    avatar_url: str | None = None
    role: WorkspaceRoleLiteral
    is_owner: bool
    joined_at: datetime


class PaginatedWorkspaceMembers(BaseModel):
    """Paginated member list scoped to a workspace."""

    model_config = ConfigDict(extra="forbid")

    items: list[WorkspaceMemberOut]
    total: int
    limit: int
    offset: int


class UpdateMemberRoleRequest(BaseModel):
    """Input schema for `PATCH /api/v1/workspaces/{ws_id}/members/{uid}`."""

    model_config = ConfigDict(extra="forbid")

    role: WorkspaceRoleLiteral


class TransferOwnershipRequest(BaseModel):
    """Input schema for `POST /api/v1/workspaces/{ws_id}/transfer-ownership`."""

    model_config = ConfigDict(extra="forbid")

    target_user_id: uuid.UUID


class WorkspaceInviteCreateRequest(BaseModel):
    """Input schema for `POST /api/v1/workspaces/{ws_id}/invites`."""

    model_config = ConfigDict(extra="forbid")

    invite_type: InviteTypeLiteral
    target_email: EmailStr | None = None
    role: WorkspaceRoleLiteral = "author"
    max_uses: int = Field(default=1, ge=1, le=500)
    expires_in_hours: int | None = Field(default=None, ge=1, le=720)
    revoke_existing_codes: bool = False

    @field_validator("target_email", mode="after")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        """Normalize recipient email to lowercase."""
        if value is None:
            return None
        return value.strip().lower()

    @model_validator(mode="after")
    def check_invite_shape(self) -> "WorkspaceInviteCreateRequest":
        """Enforce required email on email invites and single-use constraint."""
        if self.invite_type == "email" and not self.target_email:
            raise ValueError("Vui lòng nhập email người nhận cho lời mời qua email.")
        if self.invite_type == "email":
            self.max_uses = 1
        return self


class WorkspaceInviteOut(BaseModel):
    """Invitation DTO returned to workspace reviewers/owners (`invite_code` returned once)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    invite_type: InviteTypeLiteral
    target_email: str | None = None
    code_hint: str | None = None
    role: WorkspaceRoleLiteral
    max_uses: int
    use_count: int
    expires_at: datetime
    revoked_at: datetime | None = None
    created_at: datetime
    invite_code: str | None = None


class WorkspaceInviteListResponse(BaseModel):
    """Active/listed workspace invitations."""

    model_config = ConfigDict(extra="forbid")

    items: list[WorkspaceInviteOut]


class AcceptInviteRequest(BaseModel):
    """Input schema accepting either an email invite token or a normalized shareable code."""

    model_config = ConfigDict(extra="forbid")

    token: str | None = Field(default=None, min_length=20, max_length=256)
    code: str | None = Field(default=None, min_length=6, max_length=32)

    @field_validator("token", mode="after")
    @classmethod
    def clean_token(cls, value: str | None) -> str | None:
        """Reject null bytes and trim email invite token."""
        if value is None:
            return None
        cleaned = _reject_null_byte(value).strip()
        return cleaned or None

    @field_validator("code", mode="after")
    @classmethod
    def clean_code(cls, value: str | None) -> str | None:
        """Normalize shareable invite code."""
        if value is None:
            return None
        return normalize_invite_code(value)

    @model_validator(mode="after")
    def require_token_or_code(self) -> "AcceptInviteRequest":
        """Require exactly one invitation credential (token or code)."""
        if bool(self.token) == bool(self.code):
            raise ValueError("Vui lòng cung cấp token hoặc mã mời hợp lệ.")
        return self


class AcceptInviteResponse(BaseModel):
    """Result after joining a workspace via email invite or code."""

    model_config = ConfigDict(extra="forbid")

    workspace: WorkspaceSummaryOut
    joined_role: WorkspaceRoleLiteral
