"""Admin dashboard Pydantic schemas."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AdminCategoryCount(BaseModel):
    """Analysis count grouped by file category."""

    model_config = ConfigDict(extra="forbid")

    category: Literal["image", "pdf", "docx"]
    count: int = Field(ge=0)


class AdminTimePoint(BaseModel):
    """Daily analysis counts split by file category."""

    model_config = ConfigDict(extra="forbid")

    date: date
    count: int = Field(ge=0)
    image_count: int = Field(ge=0)
    pdf_count: int = Field(ge=0)
    docx_count: int = Field(ge=0)


class AdminDashboardSummary(BaseModel):
    """Read-only aggregate metrics for the admin dashboard."""

    model_config = ConfigDict(extra="forbid")

    total_checks: int = Field(ge=0)
    checks_by_category: list[AdminCategoryCount]
    total_accounts: int = Field(ge=0)
    new_accounts_7_days: int = Field(ge=0)
    checks_over_time: list[AdminTimePoint]


class AdminAccountOut(BaseModel):
    """Sanitized account data shown in the admin account list."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: UUID
    email: str
    role: Literal["user", "admin"]
    is_active: bool
    created_at: datetime
    analysis_count: int = Field(ge=0)


class PaginatedAdminAccounts(BaseModel):
    """Paginated account list for admin management."""

    model_config = ConfigDict(extra="forbid")

    items: list[AdminAccountOut]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)


class AdminAccountStatusUpdate(BaseModel):
    """Change only whether an account is active."""

    model_config = ConfigDict(extra="forbid")

    is_active: bool
