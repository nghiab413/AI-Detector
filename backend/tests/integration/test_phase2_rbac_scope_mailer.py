"""Integration tests for Phase 2: Migration 0003, ScopedRepository, live RBAC require(), Mailpit."""

import asyncio
import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Annotated

import asyncpg
import httpx
import pytest
import pytest_asyncio
from fastapi import Depends
from httpx import ASGITransport
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.controllers.deps import require
from app.core.config import get_settings
from app.core.policy import AccessScope, Permission
from app.core.rate_limit import create_redis_client
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.base import ScopeViolationError
from app.repositories.chat_repository import ChatRepository
from app.repositories.file_repository import FileRepository
from app.repositories.workspace_access_repository import WorkspaceAccessRepository
from app.services.mailer import MailerService

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE2_TEST_DB = "aidetector_phase2_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
MAILPIT_API_URL = os.getenv("MAILPIT_API_URL", "http://mailpit:8025")


def _run_alembic(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE2_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _recreate_db(*, create: bool) -> None:
    settings = get_settings()
    conn = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.db_password.get_secret_value(),
        database="postgres",
    )
    try:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = $1 AND pid <> pg_backend_pid()",
            PHASE2_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE2_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE2_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase2_db() -> Iterator[str]:
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker/test stack to run Phase 2 DB tests")

    asyncio.run(_recreate_db(create=True))
    _run_alembic("upgrade", "head")
    _run_alembic("downgrade", "0002_remove_manipulation_axis")
    _run_alembic("upgrade", "head")
    try:
        yield PHASE2_TEST_DB
    finally:
        asyncio.run(_recreate_db(create=False))


@pytest_asyncio.fixture
async def phase2_engine(phase2_db: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine_from_settings(get_settings(), database_override=phase2_db)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_migration_0003_constraints_and_scoped_repository_guards(
    phase2_engine: AsyncEngine,
) -> None:
    """Verify workspace_members CHECK/UNIQUE constraints & ScopedRepository missing-scope error."""
    factory = async_sessionmaker(phase2_engine, expire_on_commit=False)

    async with factory() as session:
        owner = User(
            email=f"owner_{uuid.uuid4().hex[:8]}@example.com",
            password_hash="$argon2id$hash",
            display_name="Giảng viên A",
        )
        session.add(owner)
        await session.flush()

        ws = Workspace(
            name="Khoa CNTT",
            slug=f"khoa-cntt-{uuid.uuid4().hex[:6]}",
            created_by=owner.id,
        )
        session.add(ws)
        await session.flush()

        # Invalid CHECK constraint: is_owner=True requires role='reviewer'
        bad_member = WorkspaceMember(
            workspace_id=ws.id, user_id=owner.id, role="author", is_owner=True
        )
        session.add(bad_member)
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()

    # ScopedRepository MUST reject missing scope or missing workspace_id
    async with factory() as session:
        file_repo = FileRepository()
        analysis_repo = AnalysisRepository()
        chat_repo = ChatRepository()
        ws_repo = WorkspaceAccessRepository()

        with pytest.raises(ScopeViolationError):
            await file_repo.get_by_id_for_scope(session, file_id=uuid.uuid4(), scope=None)
        with pytest.raises(ScopeViolationError):
            await analysis_repo.get_by_id_for_scope(session, analysis_id=uuid.uuid4(), scope=None)
        with pytest.raises(ScopeViolationError):
            await chat_repo.get_session_for_scope(session, session_id=uuid.uuid4(), scope=None)
        with pytest.raises(ScopeViolationError):
            await ws_repo.get_membership(
                session,
                scope=AccessScope(actor_id=uuid.uuid4(), workspace_id=None),
            )


@pytest.mark.asyncio
async def test_live_require_dependency_idor_404_guest_403_and_me_memberships(
    phase2_engine: AsyncEngine,
) -> None:
    """Live FastAPI `require()` enforces 404 on outsider, 403 on guest write, 200 on reviewer."""
    cfg = get_settings().model_copy(
        update={
            "app_env": "test",
            "argon2_time_cost": 1,
            "argon2_memory_cost": 8192,
            "argon2_parallelism": 1,
        }
    )
    redis_client = create_redis_client(cfg, db=10)
    await redis_client.flushdb()
    factory = async_sessionmaker(phase2_engine, expire_on_commit=False)
    app = create_app(cfg, redis_client=redis_client, db_session_factory=factory)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with factory() as sess:
            yield sess

    app.dependency_overrides[get_db_session] = _override_db

    # Mount a temporary workspace-scoped test route protected by `require()`
    @app.post("/api/v1/_phase2-rbac-probe/{ws_id}")
    async def _probe_workspace_write(
        ws_id: uuid.UUID,
        scope: Annotated[
            AccessScope,
            Depends(require(Permission.CAMPAIGN_MANAGE, workspace_id_param="ws_id")),
        ],
    ) -> dict[str, str]:
        return {"ws": str(ws_id), "actor": str(scope.actor_id)}

    async def _reg_and_login(client: httpx.AsyncClient, email: str) -> tuple[str, uuid.UUID]:
        pw = "StrongPhase2Pass!99"
        r1 = await client.post("/api/v1/auth/register", json={"email": email, "password": pw})
        assert r1.status_code == 202
        r2 = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert r2.status_code == 200
        body = r2.json()
        return str(body["access_token"]), uuid.UUID(str(body["user"]["id"]))

    try:
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
            rev_token, rev_id = await _reg_and_login(
                client, f"rev_{uuid.uuid4().hex[:8]}@example.com"
            )
            guest_token, guest_id = await _reg_and_login(
                client, f"guest_{uuid.uuid4().hex[:8]}@example.com"
            )
            outsider_token, _outsider_id = await _reg_and_login(
                client, f"out_{uuid.uuid4().hex[:8]}@example.com"
            )

            ws_id = uuid.uuid4()
            async with factory() as sess:
                sess.add(
                    Workspace(
                        id=ws_id,
                        name="Lớp An toàn thông tin",
                        slug=f"attt-{ws_id.hex[:8]}",
                        created_by=rev_id,
                    )
                )
                await sess.flush()
                sess.add_all(
                    [
                        WorkspaceMember(
                            workspace_id=ws_id, user_id=rev_id, role="reviewer", is_owner=True
                        ),
                        WorkspaceMember(
                            workspace_id=ws_id, user_id=guest_id, role="guest", is_owner=False
                        ),
                    ]
                )
                await sess.commit()

            # 1. Outsider -> 404 Not Found (anti-IDOR)
            r_out = await client.post(
                f"/api/v1/_phase2-rbac-probe/{ws_id}",
                headers={"Authorization": f"Bearer {outsider_token}"},
            )
            assert r_out.status_code == 404

            # 2. Guest attempting write -> 403 Forbidden
            r_guest = await client.post(
                f"/api/v1/_phase2-rbac-probe/{ws_id}",
                headers={"Authorization": f"Bearer {guest_token}"},
            )
            assert r_guest.status_code == 403

            # 3. Reviewer -> 200 OK
            r_rev = await client.post(
                f"/api/v1/_phase2-rbac-probe/{ws_id}",
                headers={"Authorization": f"Bearer {rev_token}"},
            )
            assert r_rev.status_code == 200
            assert r_rev.json()["ws"] == str(ws_id)

            # 4. GET /api/v1/auth/me exposes system_role & memberships
            me_resp = await client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {rev_token}"},
            )
            assert me_resp.status_code == 200
            me_body = me_resp.json()
            assert me_body["system_role"] == "user"
            assert len(me_body["memberships"]) == 1
            assert me_body["memberships"][0]["workspace_id"] == str(ws_id)
            assert me_body["memberships"][0]["role"] == "reviewer"
            assert me_body["memberships"][0]["is_owner"] is True
    finally:
        await redis_client.flushdb()
        await redis_client.aclose()


@pytest.mark.asyncio
async def test_live_mailer_delivers_email_to_mailpit() -> None:
    """MailerService sends a live Vietnamese templated email to Mailpit and verifies delivery."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run live Mailpit test")

    settings = get_settings()
    mailer = MailerService(settings)
    tag = uuid.uuid4().hex[:8]
    recipient = f"phase2_{tag}@example.com"
    subject = f"Kiểm thử Mailpit Phase 2 [{tag}]"

    await mailer.send_templated_email(
        to_email=recipient,
        subject=subject,
        template_name="notification.html",
        context={
            "heading": "Xin chào từ AIDetector v2",
            "body": "Đây là email kiểm thử hệ thống Mailer & Mailpit với <b>chữ an toàn</b>.",
            "action_url": "https://localhost/dashboard",
            "action_label": "Mở AIDetector",
            "note": "Email kiểm thử tự động Phase 2.",
        },
    )

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{MAILPIT_API_URL}/api/v1/search", params={"query": tag})
        assert resp.status_code == 200
        data = resp.json()
        messages = data.get("messages", [])
        assert len(messages) >= 1
        matched = messages[0]
        assert tag in str(matched.get("Subject", ""))
        assert any(recipient in str(t.get("Address", "")) for t in matched.get("To", []))
