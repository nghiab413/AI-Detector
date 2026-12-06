"""Integration tests for Phase 4 OAuth 2.0 (Google OIDC & Facebook Graph PKCE).

Runs against REAL PostgreSQL + REAL Redis with an injected FakeOAuthProvider
implementing OAuthProviderClient (never calling external Google/Facebook network).
"""

import asyncio
import os
import subprocess
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import create_redis_client
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import AuditLog, LoginEvent, OAuthIdentity, SystemSetting, User
from app.schemas.oauth import OAuthProviderName
from app.services.oauth_client import OAuthUpstreamError, OAuthVerifiedProfile

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE4_TEST_DB = "aidetector_phase4_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
STRONG_PW = "Phase4StrongPass!2026#VN"


@dataclass
class FakeOAuthProvider:
    """In-memory test double for Google/Facebook OAuth implementing OAuthProviderClient."""

    profiles_by_code: dict[str, OAuthVerifiedProfile | OAuthUpstreamError] = field(
        default_factory=dict
    )
    recorded_authorize: list[dict[str, str]] = field(default_factory=list)
    recorded_exchanges: list[dict[str, str]] = field(default_factory=list)

    def build_authorize_url(
        self,
        *,
        provider: OAuthProviderName,
        redirect_uri: str,
        state: str,
        nonce: str,
        code_challenge: str,
    ) -> str:
        """Record start transaction parameters and return deterministic authorize URL."""
        self.recorded_authorize.append(
            {
                "provider": provider,
                "redirect_uri": redirect_uri,
                "state": state,
                "nonce": nonce,
                "code_challenge": code_challenge,
            }
        )
        qs = urlencode(
            {
                "redirect_uri": redirect_uri,
                "state": state,
                "nonce": nonce,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"https://fake-{provider}.idp.test/authorize?{qs}"

    async def exchange_and_verify(
        self,
        *,
        provider: OAuthProviderName,
        code: str,
        redirect_uri: str,
        code_verifier: str,
        expected_nonce: str,
    ) -> OAuthVerifiedProfile:
        """Validate verifier/nonce plumbing and return scripted profile or raise upstream error."""
        self.recorded_exchanges.append(
            {
                "provider": provider,
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": code_verifier,
                "expected_nonce": expected_nonce,
            }
        )
        outcome = self.profiles_by_code.get(code)
        if outcome is None:
            raise OAuthUpstreamError("unknown_test_code")
        if isinstance(outcome, OAuthUpstreamError):
            raise outcome
        return outcome


def _run_alembic_phase4(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE4_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_phase4_db(*, create: bool) -> None:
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
            PHASE4_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE4_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE4_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase4_db() -> Iterator[str]:
    """Provision isolated PostgreSQL database and test upgrade -> downgrade -> upgrade on 0005."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run Phase 4 tests")

    asyncio.run(_manage_phase4_db(create=True))
    _run_alembic_phase4("upgrade", "head")
    _run_alembic_phase4("downgrade", "0004_phase3_auth_v2_profile")
    _run_alembic_phase4("upgrade", "head")
    try:
        yield PHASE4_TEST_DB
    finally:
        asyncio.run(_manage_phase4_db(create=False))


def _phase4_settings(**overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": PHASE4_TEST_DB,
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
        "argon2_time_cost": 1,
        "argon2_memory_cost": 8192,
        "argon2_parallelism": 1,
        "auth_login_ip_limit": 200,
        "auth_oauth_ip_limit": 200,
        "oauth_google_client_id": "test-google-client-id",
        "oauth_google_client_secret": SecretStr("test-google-secret-123456"),
        "oauth_facebook_app_id": "test-facebook-app-id",
        "oauth_facebook_app_secret": SecretStr("test-facebook-secret-123456"),
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


@pytest_asyncio.fixture
async def phase4_env(
    phase4_db: str,
) -> AsyncIterator[tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], FakeOAuthProvider]]:
    """Build test ASGI app wired to real DB/Redis and FakeOAuthProvider."""
    settings = _phase4_settings()
    engine: AsyncEngine = create_engine_from_settings(settings, database_override=phase4_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=6)
    await redis.flushdb()

    fake_oauth = FakeOAuthProvider()
    app = create_app(settings=settings, redis_client=redis, oauth_client=fake_oauth)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="https://localhost", follow_redirects=False
    ) as client:
        yield client, factory, fake_oauth

    await redis.flushdb()
    await redis.aclose()
    await engine.dispose()


def _extract_state(location: str) -> str:
    return parse_qs(urlparse(location).query)["state"][0]


def _query_map(location: str) -> dict[str, list[str]]:
    return parse_qs(urlparse(location).query)


async def _oauth_signin(
    client: httpx.AsyncClient,
    fake: FakeOAuthProvider,
    *,
    provider: OAuthProviderName,
    code: str,
) -> tuple[httpx.Response, str, dict[str, object]]:
    """Run full /start -> /callback -> /auth/refresh sequence and return bearer header."""
    start_resp = await client.get(f"/api/v1/auth/oauth/{provider}/start")
    assert start_resp.status_code == 302
    assert "oauth_tx" in client.cookies
    state = _extract_state(start_resp.headers["location"])

    cb_resp = await client.get(
        f"/api/v1/auth/oauth/{provider}/callback",
        params={"code": code, "state": state},
    )
    assert cb_resp.status_code == 302
    qs = _query_map(cb_resp.headers["location"])
    if qs.get("status") != ["ok"]:
        return cb_resp, "", {}

    csrf = client.cookies.get("csrf_token")
    assert csrf
    ref_resp = await client.post(
        "/api/v1/auth/refresh",
        headers={"X-CSRF-Token": csrf, "Origin": "https://localhost"},
    )
    assert ref_resp.status_code == 200
    body = ref_resp.json()
    return cb_resp, f"Bearer {body['access_token']}", body["user"]


@pytest.mark.asyncio
async def test_phase4_unconfigured_provider_fails_closed(phase4_db: str) -> None:
    """Disabled OAuth provider returns 503 OAUTH_PROVIDER_DISABLED cleanly."""
    settings = _phase4_settings(
        oauth_google_client_id=None,
        oauth_google_client_secret=SecretStr("dev-oauth-google-unconfigured"),
    )
    engine = create_engine_from_settings(settings, database_override=phase4_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=6)
    await redis.flushdb()
    app = create_app(settings=settings, redis_client=redis, oauth_client=FakeOAuthProvider())

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://localhost",
        follow_redirects=False,
    ) as client:
        resp = await client.get("/api/v1/auth/oauth/google/start")
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "OAUTH_PROVIDER_DISABLED"

        cb = await client.get(
            "/api/v1/auth/oauth/google/callback",
            params={"code": "x", "state": "y"},
        )
        assert cb.status_code == 302
        assert _query_map(cb.headers["location"])["error"] == ["provider_disabled"]

    await redis.aclose()
    await engine.dispose()


@pytest.mark.asyncio
async def test_phase4_google_signup_replay_csrf_and_open_redirect_guards(
    phase4_env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], FakeOAuthProvider],
) -> None:
    """Test Google PKCE sign-up, replay/CSRF rejection, redirect blocks, & passwordless auth."""
    client, factory, fake = phase4_env
    fake.profiles_by_code["code-g-new"] = OAuthVerifiedProfile(
        provider="google",
        subject="g-sub-new-001",
        email="new.oauth.user@example.com",
        email_verified=True,
        display_name="New OAuth User",
    )

    # 1. Open redirect rejection on start & link-start
    for bad_next in ("https://evil.com", "//evil.com", "/\\evil"):
        r = await client.get("/api/v1/auth/oauth/google/start", params={"next": bad_next})
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"

    bad_cb = await client.get(
        "/api/v1/auth/oauth/google/start",
        params={"redirect_uri": "https://evil.com/api/v1/auth/oauth/google/callback"},
    )
    assert bad_cb.status_code == 400

    # 2. Valid Google start -> callback -> refresh
    start_resp = await client.get("/api/v1/auth/oauth/google/start")
    assert start_resp.status_code == 302
    auth_loc = start_resp.headers["location"]
    assert "code_challenge_method=S256" in auth_loc
    assert start_resp.headers["cache-control"] == "no-store"
    state = _extract_state(auth_loc)

    # 3. Tampered / missing CSRF cookie blocked without consuming legitimate flow
    async with httpx.AsyncClient(
        transport=client._transport,
        base_url="https://localhost",
        follow_redirects=False,
    ) as victim_no_cookie:
        csrf_fail = await victim_no_cookie.get(
            "/api/v1/auth/oauth/google/callback",
            params={"code": "code-g-new", "state": state},
        )
        assert csrf_fail.status_code == 302
        assert _query_map(csrf_fail.headers["location"])["error"] == ["invalid_state"]

    # 4. Legitimate callback succeeds
    saved_cookie = client.cookies.get("oauth_tx")
    assert saved_cookie is not None
    cb_resp = await client.get(
        "/api/v1/auth/oauth/google/callback",
        params={"code": "code-g-new", "state": state},
    )
    assert cb_resp.status_code == 302
    assert _query_map(cb_resp.headers["location"])["status"] == ["ok"]
    assert fake.recorded_exchanges[-1]["code_verifier"]
    assert fake.recorded_exchanges[-1]["expected_nonce"] == fake.recorded_authorize[-1]["nonce"]

    # 5. Replay attack reusing old cookie + state fails cleanly (GETDEL single-use)
    replay_resp = await client.get(
        "/api/v1/auth/oauth/google/callback",
        params={"code": "code-g-new", "state": state},
        cookies={"oauth_tx": saved_cookie},
    )
    assert replay_resp.status_code == 302
    assert _query_map(replay_resp.headers["location"])["error"] == ["invalid_state"]

    # 6. Exchange cookie into access token -> user is verified & has_password=False
    csrf = client.cookies.get("csrf_token")
    assert csrf
    ref = await client.post(
        "/api/v1/auth/refresh",
        headers={"X-CSRF-Token": csrf, "Origin": "https://localhost"},
    )
    assert ref.status_code == 200
    user_dto = ref.json()["user"]
    assert user_dto["email"] == "new.oauth.user@example.com"
    assert user_dto["has_password"] is False
    assert user_dto["email_verified_at"] is not None

    # 7. Password login on passwordless account cleanly fails 401
    bad_pw_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "new.oauth.user@example.com", "password": STRONG_PW},
    )
    assert bad_pw_login.status_code == 401

    # 8. Check DB state: nullable password_hash, google LoginEvent, zero stored provider tokens
    async with factory() as db:
        u = (
            await db.execute(select(User).where(User.email == "new.oauth.user@example.com"))
        ).scalar_one()
        assert u.password_hash is None
        ident = (
            await db.execute(select(OAuthIdentity).where(OAuthIdentity.user_id == u.id))
        ).scalar_one()
        assert ident.provider == "google"
        assert ident.provider_user_id == "g-sub-new-001"
        evts = (
            (
                await db.execute(
                    select(LoginEvent)
                    .where(LoginEvent.user_id == u.id)
                    .order_by(LoginEvent.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        assert len(evts) == 2
        assert evts[0].method == "google"
        assert evts[0].outcome == "success"
        assert evts[1].method == "password"
        assert evts[1].outcome == "failed"

        # Confirm schema columns on oauth_identities have no token columns
        cols = (
            (
                await db.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'oauth_identities'"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert all("token" not in c and "secret" not in c for c in cols)


@pytest.mark.asyncio
async def test_phase4_anti_takeover_fb_email_missing_and_reg_toggle(
    phase4_env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], FakeOAuthProvider],
) -> None:
    """Verify Facebook anti-takeover, unverified Google block, FB missing email, & reg flag."""
    client, factory, fake = phase4_env

    # Create classic email+password user alice@example.com
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "alice.existing@example.com", "password": STRONG_PW},
    )
    assert reg.status_code == 202

    # 1. Facebook login matching alice.existing@example.com -> BLOCKED with link_required!
    fake.profiles_by_code["fb-collision"] = OAuthVerifiedProfile(
        provider="facebook",
        subject="fb-attacker-sub",
        email="alice.existing@example.com",
        email_verified=False,
        display_name="Attacker FB",
    )
    client.cookies.clear()
    cb_fb, _, _ = await _oauth_signin(client, fake, provider="facebook", code="fb-collision")
    assert _query_map(cb_fb.headers["location"])["error"] == ["link_required"]
    assert "refresh_token" not in cb_fb.cookies

    # 2. Google email_verified=False matching existing email -> BLOCKED (link_required)
    fake.profiles_by_code["g-unverified"] = OAuthVerifiedProfile(
        provider="google",
        subject="g-unverified-sub",
        email="alice.existing@example.com",
        email_verified=False,
    )
    cb_unv, _, _ = await _oauth_signin(client, fake, provider="google", code="g-unverified")
    assert _query_map(cb_unv.headers["location"])["error"] == ["link_required"]

    # 3. Google login with email_verified=True matching existing email -> AUTO-LINKED & logged in!
    fake.profiles_by_code["g-verified-alice"] = OAuthVerifiedProfile(
        provider="google",
        subject="g-verified-alice-sub",
        email="alice.existing@example.com",
        email_verified=True,
    )
    cb_ok, auth_header, user_dto = await _oauth_signin(
        client, fake, provider="google", code="g-verified-alice"
    )
    assert _query_map(cb_ok.headers["location"])["status"] == ["ok"]
    assert auth_header.startswith("Bearer ")
    assert user_dto["email"] == "alice.existing@example.com"
    assert user_dto["email_verified_at"] is not None

    # 4. Facebook missing email permission -> email_unavailable
    client.cookies.clear()
    fake.profiles_by_code["fb-no-email"] = OAuthVerifiedProfile(
        provider="facebook",
        subject="fb-no-email-sub",
        email=None,
        email_verified=False,
    )
    cb_no_email, _, _ = await _oauth_signin(client, fake, provider="facebook", code="fb-no-email")
    assert _query_map(cb_no_email.headers["location"])["error"] == ["email_unavailable"]

    # 5. User-cancelled (?error=access_denied) & upstream failure -> clean error redirects
    start_r = await client.get("/api/v1/auth/oauth/google/start")
    state_cancel = _extract_state(start_r.headers["location"])
    cancel_cb = await client.get(
        "/api/v1/auth/oauth/google/callback",
        params={"error": "access_denied", "state": state_cancel},
    )
    assert _query_map(cancel_cb.headers["location"])["error"] == ["access_denied"]

    fake.profiles_by_code["bad-code"] = OAuthUpstreamError("invalid_id_token_nonce")
    cb_err, _, _ = await _oauth_signin(client, fake, provider="google", code="bad-code")
    assert _query_map(cb_err.headers["location"])["error"] == ["provider_error"]

    # 6. registration_enabled=false blocks new OAuth sign-ups while allowing existing identities
    async with factory() as db:
        await db.merge(SystemSetting(key="registration_enabled", value_json={"enabled": False}))
        await db.commit()

    try:
        fake.profiles_by_code["g-brand-new"] = OAuthVerifiedProfile(
            provider="google",
            subject="g-blocked-signup",
            email="blocked.signup@example.com",
            email_verified=True,
        )
        cb_reg_off, _, _ = await _oauth_signin(client, fake, provider="google", code="g-brand-new")
        assert _query_map(cb_reg_off.headers["location"])["error"] == ["registration_disabled"]

        # Existing alice auto-linked identity still signs in!
        cb_existing_ok, header_ok, _ = await _oauth_signin(
            client, fake, provider="google", code="g-verified-alice"
        )
        assert _query_map(cb_existing_ok.headers["location"])["status"] == ["ok"]
        assert header_ok.startswith("Bearer ")
    finally:
        async with factory() as db:
            await db.merge(SystemSetting(key="registration_enabled", value_json={"enabled": True}))
            await db.commit()


@pytest.mark.asyncio
async def test_phase4_link_unlink_last_method_set_password_and_delete(
    phase4_env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], FakeOAuthProvider],
) -> None:
    """Verify link/unlink, 409 LAST_AUTH_METHOD guard, conflict, set password, & delete."""
    client, factory, fake = phase4_env

    # 1. Passwordless user signs up with Google
    fake.profiles_by_code["g-sole"] = OAuthVerifiedProfile(
        provider="google",
        subject="g-sole-sub",
        email="sole.oauth@example.com",
        email_verified=True,
        display_name="Sole OAuth",
    )
    client.cookies.clear()
    _, bearer_sole, _ = await _oauth_signin(client, fake, provider="google", code="g-sole")

    # 2. GET /me/oauth -> has_password=False, can_unlink=False
    me_oauth = await client.get("/api/v1/me/oauth", headers={"Authorization": bearer_sole})
    assert me_oauth.status_code == 200
    assert me_oauth.json()["has_password"] is False
    assert me_oauth.json()["can_unlink"] is False
    assert len(me_oauth.json()["items"]) == 1

    # 3. Unlinking sole provider returns 409 LAST_AUTH_METHOD
    cannot_unlink = await client.delete(
        "/api/v1/me/oauth/google", headers={"Authorization": bearer_sole}
    )
    assert cannot_unlink.status_code == 409
    assert cannot_unlink.json()["error"]["code"] == "LAST_AUTH_METHOD"

    # 4. Open redirect validation on link-start
    bad_link = await client.post(
        "/api/v1/me/oauth/facebook/link-start",
        json={"next_path": "https://evil.com"},
        headers={"Authorization": bearer_sole},
    )
    assert bad_link.status_code == 400

    # 5. Authenticated link Facebook -> callback status=linked -> can_unlink=True -> unlink FB
    link_start = await client.post(
        "/api/v1/me/oauth/facebook/link-start",
        json={"next_path": "/settings?tab=linked"},
        headers={"Authorization": bearer_sole},
    )
    assert link_start.status_code == 200
    fb_state = _extract_state(link_start.json()["authorize_url"])
    fake.profiles_by_code["fb-link-sole"] = OAuthVerifiedProfile(
        provider="facebook",
        subject="fb-sole-sub",
        email="fb.alias@example.com",
        email_verified=False,
    )
    link_cb = await client.get(
        "/api/v1/auth/oauth/facebook/callback",
        params={"code": "fb-link-sole", "state": fb_state},
    )
    assert link_cb.status_code == 302
    assert _query_map(link_cb.headers["location"])["status"] == ["linked"]

    # Another user trying to link the same Google sub gets error=already_linked!
    client_b = httpx.AsyncClient(
        transport=client._transport,
        base_url="https://localhost",
        follow_redirects=False,
    )
    async with client_b:
        fake.profiles_by_code["fb-user-b"] = OAuthVerifiedProfile(
            provider="facebook",
            subject="fb-user-b-sub",
            email="user.b.oauth@example.com",
            email_verified=False,
        )
        _, bearer_b, _ = await _oauth_signin(client_b, fake, provider="facebook", code="fb-user-b")
        b_link_start = await client_b.post(
            "/api/v1/me/oauth/google/link-start",
            json={"next_path": "/settings?tab=linked"},
            headers={"Authorization": bearer_b},
        )
        assert b_link_start.status_code == 200
        conflict_cb = await client_b.get(
            "/api/v1/auth/oauth/google/callback",
            params={
                "code": "g-sole",
                "state": _extract_state(b_link_start.json()["authorize_url"]),
            },
        )
        assert conflict_cb.status_code == 302
        assert _query_map(conflict_cb.headers["location"])["error"] == ["already_linked"]

        # Verify passwordless FB user can delete account ONLY with exact confirm_email
        bad_del_empty = await client_b.request(
            "DELETE",
            "/api/v1/account",
            json={},
            headers={"Authorization": bearer_b},
        )
        assert bad_del_empty.status_code == 401
        bad_del_wrong = await client_b.request(
            "DELETE",
            "/api/v1/account",
            json={"confirm_email": "wrong@example.com"},
            headers={"Authorization": bearer_b},
        )
        assert bad_del_wrong.status_code == 401
        ok_del = await client_b.request(
            "DELETE",
            "/api/v1/account",
            json={"confirm_email": "USER.B.OAUTH@example.com"},
            headers={"Authorization": bearer_b},
        )
        assert ok_del.status_code == 204

    # 6. User sole now sets initial password (without current_password) & unlinks both!
    me_oauth_2 = await client.get("/api/v1/me/oauth", headers={"Authorization": bearer_sole})
    assert me_oauth_2.json()["can_unlink"] is True

    unlink_fb = await client.delete(
        "/api/v1/me/oauth/facebook", headers={"Authorization": bearer_sole}
    )
    assert unlink_fb.status_code == 204

    # Set initial password -> now Google can also be unlinked cleanly
    set_pw = await client.post(
        "/api/v1/me/password",
        json={"new_password": STRONG_PW},
        headers={"Authorization": bearer_sole},
    )
    assert set_pw.status_code == 200

    unlink_g = await client.delete(
        "/api/v1/me/oauth/google", headers={"Authorization": bearer_sole}
    )
    assert unlink_g.status_code == 204

    # 7. Passworded user CANNOT delete account using confirm_email alone (must pass password)
    bad_del_pw_user = await client.request(
        "DELETE",
        "/api/v1/account",
        json={"confirm_email": "sole.oauth@example.com"},
        headers={"Authorization": bearer_sole},
    )
    assert bad_del_pw_user.status_code == 401

    # Confirm audit events recorded for link & unlink
    async with factory() as db:
        events = (
            (
                await db.execute(
                    select(AuditLog.event_type).where(AuditLog.event_type.like("auth.oauth.%"))
                )
            )
            .scalars()
            .all()
        )
        assert "auth.oauth.registered" in events
        assert "auth.oauth.linked" in events
        assert "auth.oauth.unlinked" in events
        assert "auth.oauth.link_conflict" in events
