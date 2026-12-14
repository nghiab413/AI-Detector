"""Admin-only dashboard HTTP router."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_admin_service, require_admin
from app.core.exceptions import AppError
from app.db.session import get_db_session
from app.models.user import User
from app.schemas.admin import (
    AdminAccountOut,
    AdminAccountStatusUpdate,
    AdminDashboardSummary,
    PaginatedAdminAccounts,
)
from app.services.admin import AdminService

admin_router = APIRouter(prefix="/admin", tags=["admin"])

DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
AdminUserDep = Annotated[User, Depends(require_admin)]
AdminServiceDep = Annotated[AdminService, Depends(get_admin_service)]


@admin_router.get("/dashboard", response_model=AdminDashboardSummary)
async def get_admin_dashboard(
    _current_user: AdminUserDep,
    session: DbSessionDep,
    admin_service: AdminServiceDep,
) -> AdminDashboardSummary:
    """Return aggregate metrics to authenticated admin users only."""
    return await admin_service.get_dashboard(session)


@admin_router.get("/accounts", response_model=PaginatedAdminAccounts)
async def list_admin_accounts(
    _current_user: AdminUserDep,
    session: DbSessionDep,
    admin_service: AdminServiceDep,
    search: Annotated[str | None, Query(min_length=1, max_length=255)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedAdminAccounts:
    """List sanitized account rows for admin management."""
    return await admin_service.list_accounts(
        session,
        search=search,
        limit=limit,
        offset=offset,
    )


@admin_router.patch("/accounts/{user_id}", response_model=AdminAccountOut)
async def update_admin_account_status(
    user_id: uuid.UUID,
    payload: AdminAccountStatusUpdate,
    current_user: AdminUserDep,
    session: DbSessionDep,
    admin_service: AdminServiceDep,
) -> AdminAccountOut:
    """Lock or unlock another account; admins cannot disable themselves."""
    try:
        return await admin_service.set_account_active(
            session,
            admin_user_id=current_user.id,
            user_id=user_id,
            payload=payload,
        )
    except ValueError as exc:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="BAD_REQUEST",
            message="Không thể khóa tài khoản quản trị đang đăng nhập.",
        ) from exc
    except LookupError as exc:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RESOURCE_NOT_FOUND",
            message="Không tìm thấy tài khoản.",
        ) from exc
