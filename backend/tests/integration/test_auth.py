"""Integration tests for Phase 3 Auth, JWT, Refresh Rotation, Reuse Detection, CSRF & Lockout.

Runs against REAL PostgreSQL (`aidetector_auth_test`) and REAL Redis (DB 2) — never mocks DB.
"""

import asyncio
import os
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import create_redis_client
from app.core.security import hash_refresh_token
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import AuditLog, FileRecord, RefreshToken, User

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
AUTH_TEST_DB = "aidetector_auth_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
STRONG_PW = "SecurePassphrase!2026#VN"
NEW_STRONG_PW = "NewSecurePassphrase!2026#VN"
UNICODE_PW = "MậtKhẩuAnToàn🔐TiếngViệt2026!"


def _run_alembic_auth(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = AUTH_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_auth_db(*, create: bool) -> None:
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
            AUTH_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{AUTH_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{AUTH_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def auth_test_db() -> Iterator[str]:
    """Provision isolated migrated PostgreSQL DB for Phase 3 integration tests."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker/test stack to run auth tests")

    asyncio.run(_manage_auth_db(create=True))
    _run_alembic_auth("upgrade", "head")
    try:
        yield AUTH_TEST_DB
    finally:
        asyncio.run(_manage_auth_db(create=False))


def _auth_test_settings(**overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": AUTH_TEST_DB,
        "postgres_user": base.postgres_user,
        "db_password": base.db_password,
        "redis_host": base.redis_host,
        "redis_port": base.redis_port,
        "redis_password": base.redis_password,
        "jwt_secret": base.jwt_secret,
        "rustfs_app_access_key": base.rustfs_app_access_key,
        "rustfs_app_secret_key": base.rustfs_app_secret_key,
        "deepseek_api_key": base.deepseek_api_key,
        "argon2_time_cost": 1,
        "argon2_memory_cost": 8192,
        "argon2_parallelism": 1,
        "auth_login_ip_limit": 200,
        "auth_register_ip_limit": 200,
        "auth_refresh_ip_limit": 200,
        "auth_lockout_threshold": 5,
        "auth_lockout_base_seconds": 1,
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


@pytest_asyncio.fixture
async def auth_env(
    auth_test_db: str,
) -> AsyncIterator[tuple[httpx.AsyncClient, AsyncEngine, async_sessionmaker[AsyncSession]]]:
    """Provide AsyncClient wired to isolated PostgreSQL DB and Redis DB 2."""
    settings = _auth_test_settings()
    engine = create_engine_from_settings(settings, database_override=auth_test_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=2)
    await redis.flushdb()

    app = create_app(settings, redis_client=redis)

    async def _override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_session
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        try:
            yield client, engine, factory
        finally:
            await redis.flushdb()
            await redis.aclose()
            await engine.dispose()


def _extract_set_cookie_headers(response: httpx.Response) -> list[str]:
    return [v for k, v in response.headers.multi_items() if k.lower() == "set-cookie"]


def _cookie_header(**cookies: str) -> dict[str, str]:
    return {"Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items())}


@pytest.mark.asyncio
async def test_register_login_duplicate_case_and_cookie_flags(
    auth_env: tuple[httpx.AsyncClient, AsyncEngine, async_sessionmaker[AsyncSession]],
) -> None:
    """Register/login happy path, duplicate email anti-enumeration, cookie flags, Unicode PW."""
    client, _, factory = auth_env
    email = f"User_{uuid.uuid4().hex[:8]}@Example.COM"

    reg1 = await client.post("/api/v1/auth/register", json={"email": email, "password": UNICODE_PW})
    reg2 = await client.post(
        "/api/v1/auth/register",
        json={"email": email.lower(), "password": "DifferentStrongPassword!999"},
    )
    assert reg1.status_code == 202
    assert reg2.status_code == 202
    assert reg1.json() == reg2.json()

    # Original password still works; duplicate register did not overwrite it
    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": email.lower(), "password": "DifferentStrongPassword!999"},
    )
    assert bad_login.status_code == 401

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email.lower(), "password": UNICODE_PW},
    )
    assert login.status_code == 200
    body = login.json()
    assert "access_token" in body
    assert "refresh_token" not in body
    assert body["user"]["email"] == email.lower()
    assert "password_hash" not in body["user"]

    # Verify strict security flags on refresh_token cookie
    set_cookies = _extract_set_cookie_headers(login)
    refresh_hdr = next(h for h in set_cookies if h.startswith("refresh_token="))
    lowered_hdr = refresh_hdr.lower()
    assert "httponly" in lowered_hdr
    assert "secure" in lowered_hdr
    assert "samesite=strict" in lowered_hdr
    assert "path=/api/v1/auth" in lowered_hdr

    # Verify raw password & raw refresh token are NEVER stored in PostgreSQL
    raw_refresh = login.cookies["refresh_token"]
    assert raw_refresh not in login.text
    assert UNICODE_PW not in login.text

    async with factory() as session:
        user = (await session.execute(select(User).where(User.email == email.lower()))).scalar_one()
        assert user.password_hash is not None
        assert user.password_hash.startswith("$argon2id$")
        assert UNICODE_PW not in user.password_hash

        token_row = (
            await session.execute(select(RefreshToken).where(RefreshToken.user_id == user.id))
        ).scalar_one()
        assert token_row.token_hash == hash_refresh_token(raw_refresh)
        assert token_row.token_hash != raw_refresh


@pytest.mark.asyncio
async def test_weak_empty_long_null_passwords_rejected(
    auth_env: tuple[httpx.AsyncClient, AsyncEngine, async_sessionmaker[AsyncSession]],
) -> None:
    """Common, empty, short, >128 char, and null-byte passwords fail validation with 422."""
    client, _, _ = auth_env
    for bad_pw in ("", "short123", "password1234", "a" * 129, "ValidPass\x00Word123"):
        resp = await client.post(
            "/api/v1/auth/register",
            json={"email": f"pw_{uuid.uuid4().hex[:6]}@example.com", "password": bad_pw},
        )
        assert resp.status_code == 422


@pytest.mark.asyncio
async def test_wrong_password_vs_missing_user_identical_response_and_timing(
    auth_env: tuple[httpx.AsyncClient, AsyncEngine, async_sessionmaker[AsyncSession]],
) -> None:
    """Wrong password and unknown email produce identical 401 responses and similar timing."""
    client, _, _ = auth_env
    existing_email = f"timing_{uuid.uuid4().hex[:8]}@example.com"
    await client.post(
        "/api/v1/auth/register", json={"email": existing_email, "password": STRONG_PW}
    )

    t0 = time.perf_counter()
    resp_existing = await client.post(
        "/api/v1/auth/login",
        json={"email": existing_email, "password": "WrongPassword!2026"},
    )
    d_existing = time.perf_counter() - t0

    t1 = time.perf_counter()
    missing_email = f"missing_{uuid.uuid4().hex[:8]}@example.com"
    resp_missing = await client.post(
        "/api/v1/auth/login",
        json={"email": missing_email, "password": "WrongPassword!2026"},
    )
    d_missing = time.perf_counter() - t1

    assert resp_existing.status_code == resp_missing.status_code == 401
    assert resp_existing.json()["error"]["code"] == resp_missing.json()["error"]["code"]
    assert resp_existing.json()["error"]["message"] == resp_missing.json()["error"]["message"]
    # Both execute Argon2id, so timing difference remains bounded
    assert abs(d_existing - d_missing) < 0.5


@pytest.mark.asyncio
async def test_brute_force_lockout_and_reset_after_window(
    auth_env: tuple[httpx.AsyncClient, AsyncEngine, async_sessionmaker[AsyncSession]],
) -> None:
    """Exceeding login failure threshold triggers 429 lockout and clears after TTL expires."""
    client, _, _ = auth_env
    email = f"brute_{uuid.uuid4().hex[:8]}@example.com"
    await client.post("/api/v1/auth/register", json={"email": email, "password": STRONG_PW})

    for attempt in range(4):
        resp = await client.post(
            "/api/v1/auth/login", json={"email": email, "password": f"WrongPass!{attempt}000"}
        )
        assert resp.status_code == 401

    locked = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": "WrongPass!5000"}
    )
    assert locked.status_code == 429
    assert "Retry-After" in locked.headers

    # Even right password is blocked while lockout TTL is active
    still_locked = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": STRONG_PW}
    )
    assert still_locked.status_code == 429

    # Lockout base is 1 second in test settings -> wait and verify recovery
    await asyncio.sleep(1.2)
    recovered = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": STRONG_PW}
    )
    assert recovered.status_code == 200


@pytest.mark.asyncio
async def test_refresh_rotation_reuse_detection_csrf_and_race_condition(
    auth_env: tuple[httpx.AsyncClient, AsyncEngine, async_sessionmaker[AsyncSession]],
) -> None:
    """Refresh enforces CSRF, rotates atomically under race, and revokes family on reuse."""
    client, _, factory = auth_env
    email = f"refresh_{uuid.uuid4().hex[:8]}@example.com"
    await client.post("/api/v1/auth/register", json={"email": email, "password": STRONG_PW})
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    assert login.status_code == 200

    refresh_1 = login.cookies["refresh_token"]
    csrf_1 = login.cookies["csrf_token"]
    access_1 = login.json()["access_token"]

    # Missing CSRF -> 403
    no_csrf = await client.post(
        "/api/v1/auth/refresh",
        headers=_cookie_header(refresh_token=refresh_1, csrf_token=csrf_1),
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "CSRF_FAILED"

    # Cross-site Origin -> 403
    bad_origin = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "X-CSRF-Token": csrf_1,
            "Origin": "https://evil.example",
            **_cookie_header(refresh_token=refresh_1, csrf_token=csrf_1),
        },
    )
    assert bad_origin.status_code == 403

    # Cross-site Sec-Fetch-Site -> 403
    bad_fetch_site = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "X-CSRF-Token": csrf_1,
            "Sec-Fetch-Site": "cross-site",
            **_cookie_header(refresh_token=refresh_1, csrf_token=csrf_1),
        },
    )
    assert bad_fetch_site.status_code == 403

    # Missing refresh cookie with valid CSRF -> 401
    missing_refresh = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "X-CSRF-Token": csrf_1,
            "Origin": "https://localhost",
            **_cookie_header(csrf_token=csrf_1),
        },
    )
    assert missing_refresh.status_code == 401

    # Access token used as refresh cookie -> 401
    wrong_use = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "X-CSRF-Token": csrf_1,
            "Origin": "https://localhost",
            **_cookie_header(refresh_token=access_1, csrf_token=csrf_1),
        },
    )
    assert wrong_use.status_code == 401

    # Refresh token used as Bearer access token -> 401; missing Bearer -> 401
    refresh_as_bearer = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh_1}"}
    )
    assert refresh_as_bearer.status_code == 401
    assert (await client.get("/api/v1/auth/me")).status_code == 401

    # Valid rotation
    rot = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "X-CSRF-Token": csrf_1,
            "Origin": "https://localhost",
            **_cookie_header(refresh_token=refresh_1, csrf_token=csrf_1),
        },
    )
    assert rot.status_code == 200
    refresh_2 = rot.cookies["refresh_token"]
    csrf_2 = rot.cookies["csrf_token"]
    assert refresh_2 != refresh_1

    # Reuse old refresh_1 -> 401 AUTH_REFRESH_REUSED and ENTIRE family (including refresh_2) revoked
    reuse = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "X-CSRF-Token": csrf_2,
            "Origin": "https://localhost",
            **_cookie_header(refresh_token=refresh_1, csrf_token=csrf_2),
        },
    )
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "AUTH_REFRESH_REUSED"

    # refresh_2 is now dead too!
    dead_after_reuse = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "X-CSRF-Token": csrf_2,
            "Origin": "https://localhost",
            **_cookie_header(refresh_token=refresh_2, csrf_token=csrf_2),
        },
    )
    assert dead_after_reuse.status_code == 401

    async with factory() as session:
        audit_events = (
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.event_type == "auth.token.reuse")
                )
            )
            .scalars()
            .all()
        )
        assert len(audit_events) >= 1

    # Race condition: two concurrent refresh requests with the SAME token -> ONLY ONE succeeds!
    login2 = await client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    race_token = login2.cookies["refresh_token"]
    race_csrf = login2.cookies["csrf_token"]

    race_headers = {
        "X-CSRF-Token": race_csrf,
        "Origin": "https://localhost",
        **_cookie_header(refresh_token=race_token, csrf_token=race_csrf),
    }
    r1, r2 = await asyncio.gather(
        client.post("/api/v1/auth/refresh", headers=race_headers),
        client.post("/api/v1/auth/refresh", headers=race_headers),
    )
    assert sorted([r1.status_code, r2.status_code]) == [200, 401]


@pytest.mark.asyncio
async def test_change_password_verifies_old_password_and_revokes_sessions(
    auth_env: tuple[httpx.AsyncClient, AsyncEngine, async_sessionmaker[AsyncSession]],
) -> None:
    """Change password, reject wrong/same password, and revoke every refresh session."""
    client, _, _ = auth_env
    email = f"change_password_{uuid.uuid4().hex[:8]}@example.com"
    await client.post("/api/v1/auth/register", json={"email": email, "password": STRONG_PW})

    session_1 = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": STRONG_PW}
    )
    session_2 = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": STRONG_PW}
    )
    access = session_2.json()["access_token"]
    csrf = session_2.cookies["csrf_token"]
    headers = {
        "Authorization": f"Bearer {access}",
        "X-CSRF-Token": csrf,
        "Origin": "https://localhost",
        **_cookie_header(csrf_token=csrf),
    }

    wrong = await client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={
            "current_password": "WrongCurrentPassword!2026",
            "new_password": NEW_STRONG_PW,
        },
    )
    assert wrong.status_code == 401

    same = await client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": STRONG_PW, "new_password": STRONG_PW},
    )
    assert same.status_code == 400

    changed = await client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": STRONG_PW, "new_password": NEW_STRONG_PW},
    )
    assert changed.status_code == 204

    old_login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": STRONG_PW}
    )
    assert old_login.status_code == 401

    new_login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": NEW_STRONG_PW}
    )
    assert new_login.status_code == 200

    old_refresh = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "X-CSRF-Token": session_1.cookies["csrf_token"],
            "Origin": "https://localhost",
            **_cookie_header(
                refresh_token=session_1.cookies["refresh_token"],
                csrf_token=session_1.cookies["csrf_token"],
            ),
        },
    )
    assert old_refresh.status_code == 401


@pytest.mark.asyncio
async def test_expired_refresh_logout_logout_all_me_and_delete_account(
    auth_env: tuple[httpx.AsyncClient, AsyncEngine, async_sessionmaker[AsyncSession]],
) -> None:
    """Verify expired refresh, logout, logout-all, /me, and account deletion cascade."""
    client, _, factory = auth_env
    email = f"lifecycle_{uuid.uuid4().hex[:8]}@example.com"
    await client.post("/api/v1/auth/register", json={"email": email, "password": STRONG_PW})

    # Session 1 & Session 2
    s1 = await client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    s2 = await client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    access = s2.json()["access_token"]
    user_id = uuid.UUID(s2.json()["user"]["id"])

    # GET /auth/me ignores spoofed user_id query param
    me = await client.get(
        f"/api/v1/auth/me?user_id={uuid.uuid4()}",
        headers={"Authorization": f"Bearer {access}"},
    )
    assert me.status_code == 200
    assert me.json()["id"] == str(user_id)

    # Logout without refresh cookie or with unknown token is idempotent (204)
    lo_empty = await client.post(
        "/api/v1/auth/logout",
        headers={
            "X-CSRF-Token": s1.cookies["csrf_token"],
            "Origin": "https://localhost",
            **_cookie_header(csrf_token=s1.cookies["csrf_token"]),
        },
    )
    assert lo_empty.status_code == 204
    lo_unknown = await client.post(
        "/api/v1/auth/logout",
        headers={
            "X-CSRF-Token": s1.cookies["csrf_token"],
            "Origin": "https://localhost",
            **_cookie_header(
                refresh_token="unknown-token-value-12345",
                csrf_token=s1.cookies["csrf_token"],
            ),
        },
    )
    assert lo_unknown.status_code == 204

    # Logout session 1 only
    lo1 = await client.post(
        "/api/v1/auth/logout",
        headers={
            "X-CSRF-Token": s1.cookies["csrf_token"],
            "Origin": "https://localhost",
            **_cookie_header(
                refresh_token=s1.cookies["refresh_token"],
                csrf_token=s1.cookies["csrf_token"],
            ),
        },
    )
    assert lo1.status_code == 204
    revoked_try = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "X-CSRF-Token": s1.cookies["csrf_token"],
            "Origin": "https://localhost",
            **_cookie_header(
                refresh_token=s1.cookies["refresh_token"],
                csrf_token=s1.cookies["csrf_token"],
            ),
        },
    )
    assert revoked_try.status_code == 401

    # Logout-all kills session 2
    lo_all = await client.post(
        "/api/v1/auth/logout-all", headers={"Authorization": f"Bearer {access}"}
    )
    assert lo_all.status_code == 204
    s2_try = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "X-CSRF-Token": s2.cookies["csrf_token"],
            "Origin": "https://localhost",
            **_cookie_header(
                refresh_token=s2.cookies["refresh_token"],
                csrf_token=s2.cookies["csrf_token"],
            ),
        },
    )
    assert s2_try.status_code == 401

    # Expired refresh token returns 401 AUTH_TOKEN_EXPIRED
    s3 = await client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    s3_hash = hash_refresh_token(s3.cookies["refresh_token"])
    async with factory() as session:
        tok = (
            await session.execute(select(RefreshToken).where(RefreshToken.token_hash == s3_hash))
        ).scalar_one()
        tok.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        session.add(
            FileRecord(
                owner_id=user_id,
                object_key=f"users/{user_id}/{uuid.uuid4()}",
                original_filename="owned.jpg",
                declared_mime="image/jpeg",
                file_category="image",
                declared_size=512,
                expires_at=datetime.now(UTC) + timedelta(days=30),
            )
        )
        await session.commit()

    exp_resp = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "X-CSRF-Token": s3.cookies["csrf_token"],
            "Origin": "https://localhost",
            **_cookie_header(
                refresh_token=s3.cookies["refresh_token"],
                csrf_token=s3.cookies["csrf_token"],
            ),
        },
    )
    assert exp_resp.status_code == 401
    assert exp_resp.json()["error"]["code"] == "AUTH_TOKEN_EXPIRED"

    # Delete account requires right password
    bad_del = await client.request(
        "DELETE",
        "/api/v1/account",
        headers={"Authorization": f"Bearer {access}"},
        json={"password": "WrongPassword!999"},
    )
    assert bad_del.status_code == 401

    good_del = await client.request(
        "DELETE",
        "/api/v1/account",
        headers={"Authorization": f"Bearer {access}"},
        json={"password": STRONG_PW},
    )
    assert good_del.status_code == 204

    # Access token of deleted user is rejected immediately
    after_del = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert after_del.status_code == 401

    # Owned files and refresh tokens are wiped by cascade
    async with factory() as session:
        assert (await session.get(User, user_id)) is None
        files = (
            (await session.execute(select(FileRecord).where(FileRecord.owner_id == user_id)))
            .scalars()
            .all()
        )
        assert files == []
