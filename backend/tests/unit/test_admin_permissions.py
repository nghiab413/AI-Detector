"""Admin route permission tests without requiring PostgreSQL."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin import admin_router
from app.api.deps import get_admin_service, get_current_user, get_db_session
from app.core.exceptions import register_exception_handlers
from app.models.user import User
from app.schemas.admin import (
    AdminAccountOut,
    AdminAccountStatusUpdate,
    AdminCategoryCount,
    AdminDashboardSummary,
    AdminTimePoint,
    PaginatedAdminAccounts,
)


class _FakeAdminService:
    async def get_dashboard(self, _session: AsyncSession) -> AdminDashboardSummary:
        return AdminDashboardSummary(
            total_checks=0,
            checks_by_category=[
                AdminCategoryCount(category="image", count=0),
                AdminCategoryCount(category="pdf", count=0),
                AdminCategoryCount(category="docx", count=0),
            ],
            total_accounts=0,
            new_accounts_7_days=0,
            checks_over_time=[
                AdminTimePoint(
                    date=date(2026, 12, 1),
                    count=0,
                    image_count=0,
                    pdf_count=0,
                    docx_count=0,
                )
            ],
        )

    async def list_accounts(
        self,
        _session: AsyncSession,
        *,
        search: str | None,
        limit: int,
        offset: int,
    ) -> PaginatedAdminAccounts:
        del search
        return PaginatedAdminAccounts(
            items=[
                AdminAccountOut(
                    id=uuid4(),
                    email="account@example.com",
                    role="user",
                    is_active=True,
                    created_at=datetime.now(UTC),
                    analysis_count=2,
                )
            ],
            total=1,
            limit=limit,
            offset=offset,
        )

    async def set_account_active(
        self,
        _session: AsyncSession,
        *,
        admin_user_id,
        user_id,
        payload: AdminAccountStatusUpdate,
    ) -> AdminAccountOut:
        del admin_user_id
        return AdminAccountOut(
            id=user_id,
            email="account@example.com",
            role="user",
            is_active=payload.is_active,
            created_at=datetime.now(UTC),
            analysis_count=2,
        )


async def _fake_session() -> AsyncIterator[Any]:
    yield object()


def _build_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(admin_router, prefix="/api/v1")
    app.dependency_overrides[get_db_session] = _fake_session
    app.dependency_overrides[get_admin_service] = lambda: _FakeAdminService()
    return app


@pytest.mark.asyncio
async def test_admin_api_returns_401_without_authentication() -> None:
    app = _build_app()
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        response = await client.get("/api/v1/admin/dashboard")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_admin_api_returns_403_for_regular_user() -> None:
    app = _build_app()
    user = User(
        id=uuid4(),
        email="user@example.com",
        password_hash="$argon2id$test",
        role="user",
        is_active=True,
    )
    app.dependency_overrides[get_current_user] = lambda: user
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        response = await client.get("/api/v1/admin/dashboard")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_admin_api_returns_dashboard_for_admin() -> None:
    app = _build_app()
    user = User(
        id=uuid4(),
        email="admin@example.com",
        password_hash="$argon2id$test",
        role="admin",
        is_active=True,
    )
    app.dependency_overrides[get_current_user] = lambda: user
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        response = await client.get("/api/v1/admin/dashboard")
    assert response.status_code == 200
    assert response.json()["total_checks"] == 0


@pytest.mark.asyncio
async def test_admin_accounts_api_returns_401_without_authentication() -> None:
    app = _build_app()
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        response = await client.get("/api/v1/admin/accounts")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_admin_accounts_api_returns_403_for_regular_user() -> None:
    app = _build_app()
    user = User(
        id=uuid4(),
        email="user@example.com",
        password_hash="$argon2id$test",
        role="user",
        is_active=True,
    )
    app.dependency_overrides[get_current_user] = lambda: user
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        response = await client.get("/api/v1/admin/accounts")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_admin_accounts_api_lists_and_updates_for_admin() -> None:
    app = _build_app()
    user = User(
        id=uuid4(),
        email="admin@example.com",
        password_hash="$argon2id$test",
        role="admin",
        is_active=True,
    )
    app.dependency_overrides[get_current_user] = lambda: user
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        listed = await client.get("/api/v1/admin/accounts")
        updated = await client.patch(
            f"/api/v1/admin/accounts/{uuid4()}",
            json={"is_active": False},
        )
    assert listed.status_code == 200
    assert listed.json()["items"][0]["analysis_count"] == 2
    assert updated.status_code == 200
    assert updated.json()["is_active"] is False
