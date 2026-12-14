"""Integration tests for Phase 3 Auth v2, Password Reset, Verification, Profile & Security.

Runs against REAL PostgreSQL, REAL Redis, REAL RustFS + Nginx /storage/, and REAL Mailpit.
"""

import asyncio
import io
import os
import re
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from PIL import Image
from PIL.TiffImagePlugin import IFDRational
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import create_redis_client
from app.core.security import hash_opaque_token
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import (
    AuditLog,
    EmailVerificationToken,
    PasswordResetToken,
    RefreshToken,
    SystemSetting,
    User,
)
from app.services.auth_emails import OutgoingEmail
from app.services.mailer import MailerService
from app.services.storage import StorageService
from app.workers.avatar_task import process_avatar_image

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE3_TEST_DB = "aidetector_phase3_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
EDGE_HTTPS_URL = os.getenv("EDGE_HTTPS_URL", "https://nginx:8443")
MAILPIT_API_URL = os.getenv("MAILPIT_API_URL", "http://mailpit:8025")
STRONG_PW = "Phase3StrongPass!2026#VN"
ALT_STRONG_PW = "Phase3RotatedPass!2026#VN"


def _run_alembic_phase3(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE3_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_phase3_db(*, create: bool) -> None:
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
            PHASE3_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE3_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE3_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase3_db() -> Iterator[str]:
    """Provision isolated PostgreSQL database and test upgrade -> downgrade -> upgrade on 0004."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run Phase 3 tests")

    asyncio.run(_manage_phase3_db(create=True))
    _run_alembic_phase3("upgrade", "head")
    _run_alembic_phase3("downgrade", "0003_v2_core_schema_rbac")
    _run_alembic_phase3("upgrade", "head")
    try:
        yield PHASE3_TEST_DB
    finally:
        asyncio.run(_manage_phase3_db(create=False))


def _phase3_settings(**overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": PHASE3_TEST_DB,
        "postgres_user": base.postgres_user,
        "db_password": base.db_password,
        "redis_host": base.redis_host,
        "redis_port": base.redis_port,
        "redis_password": base.redis_password,
        "jwt_secret": base.jwt_secret,
        "rustfs_internal_endpoint": base.rustfs_internal_endpoint,
        "rustfs_public_endpoint": "https://localhost/storage",
        "rustfs_bucket": base.rustfs_bucket,
        "rustfs_app_access_key": base.rustfs_app_access_key,
        "rustfs_app_secret_key": base.rustfs_app_secret_key,
        "deepseek_api_key": base.deepseek_api_key,
        "smtp_host": base.smtp_host,
        "smtp_port": base.smtp_port,
        "smtp_use_tls": base.smtp_use_tls,
        "smtp_from_email": base.smtp_from_email,
        "argon2_time_cost": 1,
        "argon2_memory_cost": 8192,
        "argon2_parallelism": 1,
        "auth_login_ip_limit": 200,
        "auth_register_ip_limit": 200,
        "auth_refresh_ip_limit": 200,
        "auth_reset_ip_limit": 50,
        "auth_reset_email_limit": 50,
        "auth_verify_resend_limit": 50,
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


def _route_through_edge(public_url: str) -> tuple[str, str]:
    pub = urlsplit(public_url)
    edge = urlsplit(EDGE_HTTPS_URL)
    target = urlunsplit((edge.scheme, edge.netloc, pub.path, pub.query, pub.fragment))
    return target, pub.netloc


def _extract_token_from_email(mail: OutgoingEmail) -> str:
    url = str(mail.context["action_url"])
    match = re.search(r"[?&]token=([^&]+)", url)
    assert match is not None, f"Missing token in action_url: {url}"
    return match.group(1)


def _jpeg_with_gps() -> bytes:
    img = Image.new("RGB", (800, 600), color=(45, 110, 195))
    exif = img.getexif()
    exif[271] = "Phase3Phone"
    exif[305] = "Phase3 Secret GPS App"
    exif[0x8825] = {1: "N", 2: (IFDRational(10, 1), IFDRational(46, 1), IFDRational(0, 1))}
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), quality=90)
    return buf.getvalue()


@pytest_asyncio.fixture
async def phase3_env(
    phase3_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[
    tuple[
        httpx.AsyncClient,
        StorageService,
        async_sessionmaker[AsyncSession],
        Settings,
        list[OutgoingEmail],
    ]
]:
    """Provide FastAPI AsyncClient, real DB/Redis/RustFS, and Mailpit-backed email capture."""
    settings = _phase3_settings()
    engine: AsyncEngine = create_engine_from_settings(settings, database_override=phase3_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=5)
    await redis.flushdb()

    captured_emails: list[OutgoingEmail] = []
    mailer = MailerService(settings)

    async def _capture_and_optionally_deliver(
        _queue: object,
        emails: tuple[OutgoingEmail, ...],
    ) -> None:
        for mail in emails:
            captured_emails.append(mail)
            await mailer.send_templated_email(
                to_email=mail.to_email,
                subject=mail.subject,
                template_name=mail.template_name,
                context=mail.context,
                locale=mail.locale,
            )

    monkeypatch.setattr(
        "app.services.auth.dispatch_outgoing_emails",
        _capture_and_optionally_deliver,
    )
    monkeypatch.setattr(
        "app.services.profile.dispatch_outgoing_emails",
        _capture_and_optionally_deliver,
    )

    app = create_app(settings, redis_client=redis, db_session_factory=factory)

    async def _override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_session
    storage: StorageService = app.state.storage_service
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        try:
            yield client, storage, factory, settings, captured_emails
        finally:
            await redis.flushdb()
            await redis.aclose()
            await engine.dispose()


@pytest.mark.asyncio
async def test_phase3_registration_toggle_mailpit_verification_and_race(
    phase3_env: tuple[
        httpx.AsyncClient,
        StorageService,
        async_sessionmaker[AsyncSession],
        Settings,
        list[OutgoingEmail],
    ],
) -> None:
    """Verify registration_enabled toggle, Mailpit email delivery, and single-use token race."""
    client, _storage, factory, _settings, emails = phase3_env

    # 1. Seeded system_settings has registration_enabled = {"enabled": true}; toggle off -> 403
    async with factory() as session:
        setting = await session.get(SystemSetting, "registration_enabled")
        assert setting is not None
        assert setting.value_json == {"enabled": True}
        setting.value_json = {"enabled": False}
        await session.commit()

    blocked = await client.post(
        "/api/v1/auth/register",
        json={"email": f"blocked_{uuid.uuid4().hex[:6]}@example.com", "password": STRONG_PW},
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "REGISTRATION_DISABLED"

    async with factory() as session:
        setting = await session.get(SystemSetting, "registration_enabled")
        assert setting is not None
        setting.value_json = {"enabled": True}
        await session.commit()

    # 2. Register with display_name + locale="vi" -> Mailpit receives link & hash stored in DB
    tag = uuid.uuid4().hex[:8]
    user_email = f"verify_{tag}@example.com"
    emails.clear()

    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": user_email,
            "password": STRONG_PW,
            "display_name": f"TS. Nguyễn {tag}",
            "locale": "vi",
        },
    )
    assert reg.status_code == 202
    assert len(emails) == 1
    raw_token = _extract_token_from_email(emails[0])

    # Verify DB only stores SHA-256 hash (raw token NOT stored anywhere)
    async with factory() as session:
        user_row = (
            await session.execute(select(User).where(User.email == user_email))
        ).scalar_one()
        assert user_row.display_name == f"TS. Nguyễn {tag}"
        assert user_row.email_verified_at is None
        tok_row = (
            await session.execute(
                select(EmailVerificationToken).where(EmailVerificationToken.user_id == user_row.id)
            )
        ).scalar_one()
        assert tok_row.token_hash == hash_opaque_token(raw_token)
        assert len(tok_row.token_hash) == 64
        assert raw_token not in tok_row.token_hash

    # Verify live Mailpit received the rendered email
    async with httpx.AsyncClient(timeout=10.0) as mp_client:
        mp_resp = await mp_client.get(f"{MAILPIT_API_URL}/api/v1/search", params={"query": tag})
        assert mp_resp.status_code == 200
        assert any(
            user_email in str(to.get("Address", ""))
            for msg in mp_resp.json().get("messages", [])
            for to in msg.get("To", [])
        )

    # 3. Wrong/expired verification tokens fail with 400
    bad_confirm = await client.post(
        "/api/v1/auth/verify-email/confirm",
        json={"token": "completely_wrong_token_value_12345"},
    )
    assert bad_confirm.status_code == 400
    assert bad_confirm.json()["error"]["code"] == "INVALID_OR_EXPIRED_TOKEN"

    # 4. Concurrent race with exact same token: exactly 1 succeeds (200), 1 fails (400)
    r1, r2 = await asyncio.gather(
        client.post("/api/v1/auth/verify-email/confirm", json={"token": raw_token}),
        client.post("/api/v1/auth/verify-email/confirm", json={"token": raw_token}),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [200, 400], f"Expected [200, 400] race outcome, got {[r1.text, r2.text]}"

    # Reuse fails
    reuse = await client.post("/api/v1/auth/verify-email/confirm", json={"token": raw_token})
    assert reuse.status_code == 400

    # User email_verified_at is now set
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": user_email, "password": STRONG_PW},
    )
    assert login_resp.status_code == 200
    assert login_resp.json()["user"]["email_verified_at"] is not None

    # 5. Expired verification token rejected even if unused
    async with factory() as session:
        user_row = (
            await session.execute(select(User).where(User.email == user_email))
        ).scalar_one()
        expired_raw = f"exp_verify_{uuid.uuid4().hex}"
        session.add(
            EmailVerificationToken(
                user_id=user_row.id,
                token_hash=hash_opaque_token(expired_raw),
                expires_at=datetime.now(UTC) - timedelta(minutes=5),
            )
        )
        await session.commit()

    exp_resp = await client.post("/api/v1/auth/verify-email/confirm", json={"token": expired_raw})
    assert exp_resp.status_code == 400


@pytest.mark.asyncio
async def test_phase3_forgot_reset_password_anti_enumeration_and_session_revocation(
    phase3_env: tuple[
        httpx.AsyncClient,
        StorageService,
        async_sessionmaker[AsyncSession],
        Settings,
        list[OutgoingEmail],
    ],
) -> None:
    """Forgot-password never enumerates, reset is single-use + atomic, revokes all sessions."""
    client, _storage, factory, _settings, emails = phase3_env

    user_email = f"reset_{uuid.uuid4().hex[:8]}@example.com"
    await client.post("/api/v1/auth/register", json={"email": user_email, "password": STRONG_PW})
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": user_email, "password": STRONG_PW},
    )
    assert login.status_code == 200
    refresh_cookie = login.cookies.get("refresh_token")
    csrf_cookie = login.cookies.get("csrf_token")
    assert refresh_cookie and csrf_cookie

    emails.clear()
    missing_req = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": f"missing_{uuid.uuid4().hex[:8]}@example.com"},
    )
    existing_req = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": user_email.upper()},
    )
    assert missing_req.status_code == 202
    assert existing_req.status_code == 202
    assert missing_req.json() == existing_req.json()
    assert len(emails) == 1

    reset_token = _extract_token_from_email(emails[0])

    # Concurrent reset race -> exactly 1 succeeds (200), 1 fails (400)
    res_a, res_b = await asyncio.gather(
        client.post(
            "/api/v1/auth/reset-password",
            json={"token": reset_token, "new_password": ALT_STRONG_PW},
        ),
        client.post(
            "/api/v1/auth/reset-password",
            json={"token": reset_token, "new_password": ALT_STRONG_PW},
        ),
    )
    assert sorted([res_a.status_code, res_b.status_code]) == [200, 400]

    # Expired reset token fails cleanly
    async with factory() as session:
        user_row = (
            await session.execute(select(User).where(User.email == user_email))
        ).scalar_one()
        exp_reset = f"exp_reset_{uuid.uuid4().hex}"
        session.add(
            PasswordResetToken(
                user_id=user_row.id,
                token_hash=hash_opaque_token(exp_reset),
                expires_at=datetime.now(UTC) - timedelta(minutes=1),
            )
        )
        await session.commit()

    exp_res = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": exp_reset, "new_password": STRONG_PW},
    )
    assert exp_res.status_code == 400

    # Prior refresh cookie MUST be revoked after password reset
    refresh_attempt = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "Cookie": f"refresh_token={refresh_cookie}; csrf_token={csrf_cookie}",
            "X-CSRF-Token": csrf_cookie,
        },
    )
    assert refresh_attempt.status_code == 401

    # Old password fails, new password works
    assert (
        await client.post("/api/v1/auth/login", json={"email": user_email, "password": STRONG_PW})
    ).status_code == 401
    assert (
        await client.post(
            "/api/v1/auth/login", json={"email": user_email, "password": ALT_STRONG_PW}
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_phase3_profile_password_change_avatar_worker_and_security_idor(
    phase3_env: tuple[
        httpx.AsyncClient,
        StorageService,
        async_sessionmaker[AsyncSession],
        Settings,
        list[OutgoingEmail],
    ],
) -> None:
    """Test /me/profile CRUD, /me/password multi-session, avatar EXIF strip & IDOR 404."""
    client, storage, factory, settings, emails = phase3_env

    email_a = f"alice_{uuid.uuid4().hex[:8]}@example.com"
    email_b = f"bob_{uuid.uuid4().hex[:8]}@example.com"
    await client.post("/api/v1/auth/register", json={"email": email_a, "password": STRONG_PW})
    await client.post("/api/v1/auth/register", json={"email": email_b, "password": STRONG_PW})

    # Alice Session 1 (Chrome) & Session 2 (Firefox) + 1 intentional bad login for telemetry
    await client.post(
        "/api/v1/auth/login",
        json={"email": email_a, "password": "WrongPassword123!"},
        headers={"User-Agent": "Mozilla/5.0 Chrome/131.0"},
    )
    login_a1 = await client.post(
        "/api/v1/auth/login",
        json={"email": email_a, "password": STRONG_PW},
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/131.0"},
    )
    login_a2 = await client.post(
        "/api/v1/auth/login",
        json={"email": email_a, "password": STRONG_PW},
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Firefox/132.0"},
    )
    login_b = await client.post(
        "/api/v1/auth/login",
        json={"email": email_b, "password": STRONG_PW},
    )
    assert login_a1.status_code == 200
    assert login_a2.status_code == 200
    assert login_b.status_code == 200

    tok_a1 = login_a1.json()["access_token"]
    ref_a1 = login_a1.cookies["refresh_token"]
    csrf_a1 = login_a1.cookies["csrf_token"]
    ref_a2 = login_a2.cookies["refresh_token"]
    csrf_a2 = login_a2.cookies["csrf_token"]
    tok_b = login_b.json()["access_token"]
    uid_a = uuid.UUID(login_a1.json()["user"]["id"])

    hdr_a1 = {"Authorization": f"Bearer {tok_a1}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}

    # 1. Profile GET & PATCH
    prof_get = await client.get("/api/v1/me/profile", headers=hdr_a1)
    assert prof_get.status_code == 200
    assert prof_get.json()["email"] == email_a

    bad_patch = await client.patch(
        "/api/v1/me/profile",
        headers=hdr_a1,
        json={"timezone": "Not/ARealTimezone"},
    )
    assert bad_patch.status_code == 422

    patch_ok = await client.patch(
        "/api/v1/me/profile",
        headers=hdr_a1,
        json={
            "display_name": "PGS.TS Alice",
            "bio": "Forensics research lead",
            "timezone": "UTC",
            "locale": "en",
            "week_start": "monday",
        },
    )
    assert patch_ok.status_code == 200
    assert patch_ok.json()["locale"] == "en"
    assert patch_ok.json()["timezone"] == "UTC"
    assert patch_ok.json()["week_start"] == "monday"
    assert patch_ok.json()["bio"] == "Forensics research lead"

    # 2. Active sessions list + IDOR session revoke (Bob trying Alice's family -> 404)
    sessions_resp = await client.get(
        "/api/v1/me/sessions",
        headers={**hdr_a1, "Cookie": f"refresh_token={ref_a1}"},
    )
    assert sessions_resp.status_code == 200
    sess_items = sessions_resp.json()["items"]
    assert len(sess_items) == 2
    current_items = [s for s in sess_items if s["is_current"]]
    other_items = [s for s in sess_items if not s["is_current"]]
    assert len(current_items) == 1
    assert len(other_items) == 1
    other_family_id = other_items[0]["family_id"]

    idor_sess = await client.delete(f"/api/v1/me/sessions/{other_family_id}", headers=hdr_b)
    assert idor_sess.status_code == 404

    # 3. Change password keeps current session (ref_a1) valid & revokes other session (ref_a2)
    wrong_cp = await client.post(
        "/api/v1/me/password",
        headers=hdr_a1,
        json={"current_password": "WrongOldPassword123", "new_password": ALT_STRONG_PW},
    )
    assert wrong_cp.status_code == 401

    emails.clear()
    ok_cp = await client.post(
        "/api/v1/me/password",
        headers={**hdr_a1, "Cookie": f"refresh_token={ref_a1}"},
        json={"current_password": STRONG_PW, "new_password": ALT_STRONG_PW},
    )
    assert ok_cp.status_code == 200
    assert len(emails) == 1  # security alert queued

    r_keep = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "Cookie": f"refresh_token={ref_a1}; csrf_token={csrf_a1}",
            "X-CSRF-Token": csrf_a1,
        },
    )
    r_revoked = await client.post(
        "/api/v1/auth/refresh",
        headers={
            "Cookie": f"refresh_token={ref_a2}; csrf_token={csrf_a2}",
            "X-CSRF-Token": csrf_a2,
        },
    )
    assert r_keep.status_code == 200
    assert r_revoked.status_code == 401
    tok_a_refreshed = r_keep.json()["access_token"]
    hdr_a = {"Authorization": f"Bearer {tok_a_refreshed}"}

    # 4. Login stats & filtered activity + ensure no raw IP stored anywhere in login_events
    stats_resp = await client.get("/api/v1/me/security/stats?days=30", headers=hdr_a)
    assert stats_resp.status_code == 200
    stats_body = stats_resp.json()
    assert stats_body["total_logins"] == 2
    assert stats_body["failed_logins"] == 1
    assert len(stats_body["daily_series"]) == 30

    act_resp = await client.get(
        "/api/v1/me/security/login-activity?method=password&outcome=failed&limit=10",
        headers=hdr_a,
    )
    assert act_resp.status_code == 200
    assert act_resp.json()["total"] == 1
    assert act_resp.json()["items"][0]["outcome"] == "failed"

    async with factory() as session:
        raw_ips = (
            await session.execute(
                text(
                    "SELECT count(*) FROM login_events "
                    "WHERE coalesce(region_approx, '') ~ '[0-9]+\\.[0-9]+\\.[0-9]+\\.[1-9]'"
                )
            )
        ).scalar_one()
        assert raw_ips == 0
        # Confirm RefreshToken has revoked entries
        revoked_rows = (
            (
                await session.execute(
                    select(RefreshToken).where(
                        RefreshToken.user_id == uid_a,
                        RefreshToken.revoked_at.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(revoked_rows) >= 1

    # 5. Avatar presigned upload -> IDOR block -> EXIF strip worker -> signed GET -> DELETE
    avatar_bytes = _jpeg_with_gps()
    init_resp = await client.post(
        "/api/v1/me/avatar/init",
        headers=hdr_a,
        json={"content_type": "image/jpeg", "size_bytes": len(avatar_bytes)},
    )
    assert init_resp.status_code == 200
    init_data = init_resp.json()
    raw_key = str(init_data["object_key"])
    assert raw_key.startswith(f"users/{uid_a}/avatar/raw/")

    # Real PUT through Nginx edge -> RustFS
    edge_put, put_host = _route_through_edge(str(init_data["upload_url"]))
    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        put_ok = await edge_client.put(
            edge_put,
            content=avatar_bytes,
            headers={**init_data["headers"], "Host": put_host},
        )
        assert put_ok.status_code in (200, 201, 204)

    # IDOR check: Bob cannot complete Alice's avatar upload key -> 404
    idor_avatar = await client.post(
        "/api/v1/me/avatar/complete",
        headers=hdr_b,
        json={"object_key": raw_key},
    )
    assert idor_avatar.status_code == 404

    comp_resp = await client.post(
        "/api/v1/me/avatar/complete",
        headers=hdr_a,
        json={"object_key": raw_key},
    )
    assert comp_resp.status_code == 202

    worker_status = await process_avatar_image(
        user_id=uid_a,
        raw_object_key=raw_key,
        session_factory=factory,
        storage=storage,
        settings=settings,
    )
    assert worker_status == "ready"
    assert await storage.head_object(raw_key) is None  # raw object cleaned up

    prof_after = await client.get("/api/v1/me/profile", headers=hdr_a)
    assert prof_after.status_code == 200
    avatar_url = prof_after.json()["avatar_url"]
    assert avatar_url is not None and "rustfs:9000" not in avatar_url

    edge_get, get_host = _route_through_edge(avatar_url)
    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        avatar_dl = await edge_client.get(edge_get, headers={"Host": get_host})
        assert avatar_dl.status_code == 200
        dl_bytes = avatar_dl.content
        assert b"Phase3Phone" not in dl_bytes
        assert b"GPS" not in dl_bytes
        with Image.open(io.BytesIO(dl_bytes)) as clean_img:
            assert (clean_img.format or "").upper() == "WEBP"
            assert len(clean_img.getexif()) == 0
            assert clean_img.width <= 512 and clean_img.height <= 512

    # Malicious SVG uploaded as fake JPEG -> worker rejects & records profile.avatar.rejected
    svg_bytes = (
        b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200">'
        b"<!-- malicious payload test -->"
        b"<script>alert(1)</script></svg>"
    )
    svg_init = await client.post(
        "/api/v1/me/avatar/init",
        headers=hdr_a,
        json={"content_type": "image/jpeg", "size_bytes": len(svg_bytes)},
    )
    assert svg_init.status_code == 200
    svg_raw_key = str(svg_init.json()["object_key"])
    await storage.put_bytes(object_key=svg_raw_key, data=svg_bytes, content_type="image/jpeg")
    svg_status = await process_avatar_image(
        user_id=uid_a,
        raw_object_key=svg_raw_key,
        session_factory=factory,
        storage=storage,
        settings=settings,
    )
    assert svg_status == "rejected"
    async with factory() as session:
        rej_audit = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.actor_user_id == uid_a,
                        AuditLog.event_type == "profile.avatar.rejected",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(rej_audit) == 1

    # Delete avatar clears profile URL
    del_avatar = await client.delete("/api/v1/me/avatar", headers=hdr_a)
    assert del_avatar.status_code == 204
    prof_cleared = await client.get("/api/v1/me/profile", headers=hdr_a)
    assert prof_cleared.status_code == 200
    assert prof_cleared.json()["avatar_url"] is None


@pytest.mark.asyncio
async def test_phase3_rate_limits_forgot_and_verify_resend(
    phase3_db: str,
) -> None:
    """Dual forgot-password and verify-resend rate limits enforce 429 cleanly."""
    settings = _phase3_settings(auth_reset_ip_limit=2, auth_verify_resend_limit=1)
    engine = create_engine_from_settings(settings, database_override=phase3_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=5)
    await redis.flushdb()
    app = create_app(settings, redis_client=redis, db_session_factory=factory)

    async def _override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_session
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        try:
            u_email = f"rl_{uuid.uuid4().hex[:8]}@example.com"
            await client.post(
                "/api/v1/auth/register",
                json={"email": u_email, "password": STRONG_PW},
            )
            login = await client.post(
                "/api/v1/auth/login", json={"email": u_email, "password": STRONG_PW}
            )
            tok = login.json()["access_token"]

            # Forgot password limit = 2 per IP
            assert (
                await client.post("/api/v1/auth/forgot-password", json={"email": u_email})
            ).status_code == 202
            assert (
                await client.post("/api/v1/auth/forgot-password", json={"email": u_email})
            ).status_code == 202
            rl_forgot = await client.post("/api/v1/auth/forgot-password", json={"email": u_email})
            assert rl_forgot.status_code == 429

            # Verify resend limit = 1 per user
            assert (
                await client.post(
                    "/api/v1/auth/verify-email/request",
                    headers={"Authorization": f"Bearer {tok}"},
                )
            ).status_code == 202
            rl_verify = await client.post(
                "/api/v1/auth/verify-email/request",
                headers={"Authorization": f"Bearer {tok}"},
            )
            assert rl_verify.status_code == 429
        finally:
            await redis.flushdb()
            await redis.aclose()
            await engine.dispose()
