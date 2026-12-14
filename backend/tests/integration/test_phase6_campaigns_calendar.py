"""Integration tests for Phase 6 Campaigns, Policies, Alerts & Calendar (Postgres/Redis)."""

import asyncio
import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.policy import AccessScope
from app.core.rate_limit import create_redis_client
from app.core.security import PasswordService
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import AuditLog, Notification, User, WorkspaceMember
from app.models.auth_v2 import SystemSetting
from app.repositories.campaign_repository import CampaignRepository
from app.services.queue import JobQueueService, QueueName

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE6_TEST_DB = "aidetector_phase6_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
STRONG_PW = "Phase6StrongPass!2026#VN"


@dataclass
class RecordedJob:
    """In-memory record of enqueued arq background task calls."""

    job_type: str
    args: tuple[object, ...]
    queue: str


@dataclass
class _RecordingJobQueue:
    """Test double implementing JobQueueService without network/arq pool overhead."""

    jobs: list[RecordedJob] = field(default_factory=list)

    async def enqueue(
        self,
        job_type: str,
        *args: object,
        queue: QueueName = "default",
        job_id: str | None = None,
    ) -> str | None:
        del job_id
        self.jobs.append(RecordedJob(job_type=job_type, args=args, queue=queue))
        return f"fake-{len(self.jobs)}"

    async def enqueue_email(
        self,
        *,
        to_email: str,
        subject: str,
        template_name: str,
        context: dict[str, object],
        text_fallback: str | None = None,
        locale: str | None = None,
    ) -> str | None:
        return await self.enqueue(
            "send_email_job",
            to_email,
            subject,
            template_name,
            context,
            text_fallback,
            locale,
            queue="default",
        )

    async def close(self) -> None:
        return None


def _run_alembic_phase6(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE6_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_phase6_db(*, create: bool) -> None:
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
            PHASE6_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE6_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE6_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase6_db() -> Iterator[str]:
    """Provision isolated Postgres DB and verify reversible migration 0007 <-> 0006."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run Phase 6 tests")

    asyncio.run(_manage_phase6_db(create=True))
    _run_alembic_phase6("upgrade", "head")
    _run_alembic_phase6("downgrade", "0006_phase5_workspace_invites")
    _run_alembic_phase6("upgrade", "head")
    try:
        yield PHASE6_TEST_DB
    finally:
        asyncio.run(_manage_phase6_db(create=False))


def _phase6_settings(**overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": PHASE6_TEST_DB,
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
        "auth_login_ip_limit": 500,
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


@pytest_asyncio.fixture
async def phase6_env(
    phase6_db: str,
) -> AsyncIterator[
    tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        Settings,
        _RecordingJobQueue,
    ]
]:
    """Provide AsyncClient, real Postgres/Redis, and recorded email jobs."""
    settings = _phase6_settings()
    engine: AsyncEngine = create_engine_from_settings(settings, database_override=phase6_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=8)
    await redis.flushdb()

    fake_queue = _RecordingJobQueue()
    app = create_app(
        settings,
        redis_client=redis,
        job_queue=cast(JobQueueService, fake_queue),
        db_session_factory=factory,
    )

    async def _override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_session
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        try:
            yield client, factory, settings, fake_queue
        finally:
            await redis.flushdb()
            await redis.aclose()
            await engine.dispose()


async def _provision_user(
    client: httpx.AsyncClient,
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    prefix: str,
    locale: str = "vi",
    client_ip: str = "198.51.100.50",
) -> tuple[uuid.UUID, str, dict[str, str]]:
    pw = PasswordService(settings)
    email = f"{prefix}_{uuid.uuid4().hex[:8]}@example.com"
    uid = uuid.uuid4()
    async with factory() as session:
        session.add(
            User(
                id=uid,
                email=email,
                password_hash=pw.hash_password(STRONG_PW),
                display_name=prefix.title(),
                role="user",
                system_role="user",
                status="active",
                is_active=True,
                locale=locale,
                email_verified_at=datetime.now(UTC),
            )
        )
        await session.commit()

    login = await client.post(
        "/api/v1/auth/login",
        headers={"X-Forwarded-For": client_ip},
        json={"email": email, "password": STRONG_PW},
    )
    assert login.status_code == 200
    token = str(login.json()["access_token"])
    return uid, email, {"Authorization": f"Bearer {token}", "X-Forwarded-For": client_ip}


async def _add_member(
    factory: async_sessionmaker[AsyncSession],
    *,
    ws_id: uuid.UUID,
    user_id: uuid.UUID,
    role: str,
) -> None:
    async with factory() as session:
        session.add(
            WorkspaceMember(
                workspace_id=ws_id,
                user_id=user_id,
                role=role,
                is_owner=False,
            )
        )
        await session.commit()


@pytest.mark.asyncio
async def test_phase6_campaigns_rbac_visibility_upload_limit_and_lifecycle(
    phase6_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        Settings,
        _RecordingJobQueue,
    ],
) -> None:
    """Verify seeded system limit, RBAC/IDOR isolation, role visibility, and lifecycle lock."""
    client, factory, settings, queue = phase6_env

    # Verify Alembic 0007 seeded max_upload_size_mb = 20
    async with factory() as session:
        setting = await session.get(SystemSetting, "max_upload_size_mb")
        assert setting is not None
        assert setting.value_json.get("value") == 20

    _owner_id, _, hdr_owner = await _provision_user(
        client, factory, settings, prefix="p6owner", client_ip="198.51.100.51"
    )
    author_id, author_email, hdr_author = await _provision_user(
        client, factory, settings, prefix="p6author", locale="en", client_ip="198.51.100.52"
    )
    member_id, _, hdr_member = await _provision_user(
        client, factory, settings, prefix="p6member", client_ip="198.51.100.53"
    )
    guest_id, _, hdr_guest = await _provision_user(
        client, factory, settings, prefix="p6guest", client_ip="198.51.100.54"
    )
    _outsider_id, _, hdr_outsider = await _provision_user(
        client, factory, settings, prefix="p6out", client_ip="198.51.100.55"
    )

    ws_resp = await client.post(
        "/api/v1/workspaces",
        headers=hdr_owner,
        json={"name": "Khoa CNTT Phase 6", "workspace_type": "department"},
    )
    assert ws_resp.status_code == 201
    ws_id = uuid.UUID(ws_resp.json()["id"])

    await _add_member(factory, ws_id=ws_id, user_id=author_id, role="author")
    await _add_member(factory, ws_id=ws_id, user_id=member_id, role="member")
    await _add_member(factory, ws_id=ws_id, user_id=guest_id, role="guest")

    now = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)

    # Exceeding global max_upload_size_mb (25 > 20) rejected cleanly
    over_limit = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns",
        headers=hdr_owner,
        json={
            "title": "Too Heavy Upload",
            "status": "draft",
            "start_at": now.isoformat(),
            "deadline": (now + timedelta(days=3)).isoformat(),
            "max_file_size_mb": 25,
        },
    )
    assert over_limit.status_code == 400
    assert over_limit.json()["error"]["code"] == "CAMPAIGN_UPLOAD_LIMIT_EXCEEDED"

    # Author cannot create campaign -> 403 FORBIDDEN; Outsider -> 404
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/campaigns",
            headers=hdr_author,
            json={
                "title": "Author Forbidden",
                "status": "open",
                "start_at": now.isoformat(),
                "deadline": (now + timedelta(days=3)).isoformat(),
            },
        )
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/campaigns", headers=hdr_outsider)
    ).status_code == 404

    # Create Draft campaign (no notifications yet) & Open campaign (notifies Author only)
    draft_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns",
        headers=hdr_owner,
        json={
            "title": "Draft Policy Round",
            "status": "draft",
            "start_at": now.isoformat(),
            "deadline": (now + timedelta(days=4)).isoformat(),
            "end_at": (now + timedelta(days=6)).isoformat(),
            "color": "teal",
        },
    )
    assert draft_resp.status_code == 201
    draft_id = draft_resp.json()["id"]
    assert draft_resp.headers["etag"] == f'W/"campaign-{draft_id}-v1"'
    assert len(queue.jobs) == 0

    open_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns",
        headers=hdr_owner,
        json={
            "title": "Open Essay; Part 1, Alpha",
            "status": "open",
            "start_at": now.isoformat(),
            "deadline": (now + timedelta(days=5)).isoformat(),
            "end_at": (now + timedelta(days=7)).isoformat(),
            "color": "indigo",
        },
    )
    assert open_resp.status_code == 201
    open_id = open_resp.json()["id"]

    # Create a closed campaign via draft -> open -> closed
    closed_draft = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns",
        headers=hdr_owner,
        json={
            "title": "Closed Term",
            "status": "draft",
            "start_at": (now - timedelta(days=10)).isoformat(),
            "deadline": (now - timedelta(days=2)).isoformat(),
            "end_at": (now - timedelta(days=1)).isoformat(),
        },
    )
    assert closed_draft.status_code == 201
    closed_id = closed_draft.json()["id"]

    # Invalid transition draft -> closed rejected with 409 CAMPAIGN_INVALID_TRANSITION
    bad_trans = await client.patch(
        f"/api/v1/workspaces/{ws_id}/campaigns/{closed_id}",
        headers=hdr_owner,
        json={"status": "closed"},
    )
    assert bad_trans.status_code == 409
    assert bad_trans.json()["error"]["code"] == "CAMPAIGN_INVALID_TRANSITION"

    assert (
        await client.patch(
            f"/api/v1/workspaces/{ws_id}/campaigns/{closed_id}",
            headers=hdr_owner,
            json={"status": "open"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/workspaces/{ws_id}/campaigns/{closed_id}",
            headers=hdr_owner,
            json={"status": "closed"},
        )
    ).status_code == 200

    # Role visibility check:
    # Reviewer/Owner sees 3 (draft, open, closed)
    rev_list = await client.get(f"/api/v1/workspaces/{ws_id}/campaigns", headers=hdr_owner)
    assert rev_list.json()["total"] == 3

    # Author & Member see 2 (open, closed), NOT draft -> GET on draft returns 404
    auth_list = await client.get(f"/api/v1/workspaces/{ws_id}/campaigns", headers=hdr_author)
    assert {c["status"] for c in auth_list.json()["items"]} == {"open", "closed"}
    mem_list = await client.get(f"/api/v1/workspaces/{ws_id}/campaigns", headers=hdr_member)
    assert {c["status"] for c in mem_list.json()["items"]} == {"open", "closed"}
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/campaigns/{draft_id}", headers=hdr_author)
    ).status_code == 404

    # Guest sees ONLY open (1)
    guest_list = await client.get(f"/api/v1/workspaces/{ws_id}/campaigns", headers=hdr_guest)
    assert [c["status"] for c in guest_list.json()["items"]] == ["open"]

    # Archive locks edits and schedule updates permanently -> 409 CAMPAIGN_ARCHIVED
    arch_resp = await client.patch(
        f"/api/v1/workspaces/{ws_id}/campaigns/{closed_id}",
        headers=hdr_owner,
        json={"status": "archived"},
    )
    assert arch_resp.status_code == 200
    arch_etag = arch_resp.json()["etag"]

    locked_edit = await client.patch(
        f"/api/v1/workspaces/{ws_id}/campaigns/{closed_id}",
        headers=hdr_owner,
        json={"title": "Cannot Rename"},
    )
    assert locked_edit.status_code == 409
    assert locked_edit.json()["error"]["code"] == "CAMPAIGN_ARCHIVED"

    locked_sched = await client.patch(
        f"/api/v1/campaigns/{closed_id}/schedule",
        headers={**hdr_owner, "If-Match": arch_etag},
        json={
            "start_at": now.isoformat(),
            "deadline": (now + timedelta(days=1)).isoformat(),
            "end_at": (now + timedelta(days=2)).isoformat(),
        },
    )
    assert locked_sched.status_code == 409
    assert locked_sched.json()["error"]["code"] == "CAMPAIGN_ARCHIVED"

    # Author email notifications were sent ONLY to author (not member/guest/owner)
    assert any(j.args[0] == author_email for j in queue.jobs)
    assert all(j.args[0] == author_email for j in queue.jobs)
    assert open_id is not None


@pytest.mark.asyncio
async def test_phase6_calendar_optimistic_lock_race_notifications_and_ics(
    phase6_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        Settings,
        _RecordingJobQueue,
    ],
) -> None:
    """Verify 428 missing If-Match, concurrent 409 race, deduped notifications, & .ics safety."""
    client, factory, settings, _queue = phase6_env

    owner_id, _, hdr_owner = await _provision_user(
        client, factory, settings, prefix="calowner", client_ip="198.51.100.61"
    )
    author_id, _, hdr_author = await _provision_user(
        client, factory, settings, prefix="calauthor", client_ip="198.51.100.62"
    )
    outsider_id, _, hdr_outsider = await _provision_user(
        client, factory, settings, prefix="calout", client_ip="198.51.100.63"
    )

    ws_resp = await client.post(
        "/api/v1/workspaces",
        headers=hdr_owner,
        json={"name": "Calendar Studio", "workspace_type": "team"},
    )
    assert ws_resp.status_code == 201
    ws_id = uuid.UUID(ws_resp.json()["id"])
    await _add_member(factory, ws_id=ws_id, user_id=author_id, role="author")

    start = datetime(2026, 11, 1, 1, 0, tzinfo=UTC)
    dl = datetime(2026, 11, 1, 23, 59, tzinfo=UTC)
    end = datetime(2026, 11, 3, 23, 59, tzinfo=UTC)

    c_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns",
        headers=hdr_owner,
        json={
            "title": "Race Round; Safe, Test",
            "status": "open",
            "start_at": start.isoformat(),
            "deadline": dl.isoformat(),
            "end_at": end.isoformat(),
            "color": "amber",
        },
    )
    assert c_resp.status_code == 201
    cid = uuid.UUID(c_resp.json()["id"])
    etag_v1 = c_resp.headers["etag"]

    # Range > 93 days rejected -> 400 CALENDAR_RANGE_TOO_WIDE; bad TZ -> 400 INVALID_TIMEZONE
    wide_resp = await client.get(
        "/api/v1/calendar/events",
        headers=hdr_owner,
        params={
            "start": start.isoformat(),
            "end": (start + timedelta(days=120)).isoformat(),
        },
    )
    assert wide_resp.status_code == 400
    assert wide_resp.json()["error"]["code"] == "CALENDAR_RANGE_TOO_WIDE"

    bad_tz = await client.get(
        "/api/v1/calendar/events",
        headers=hdr_owner,
        params={"timezone": "Mars/Olympus"},
    )
    assert bad_tz.status_code == 400
    assert bad_tz.json()["error"]["code"] == "INVALID_TIMEZONE"

    # Outsider querying workspace_id -> 404 anti-IDOR
    assert (
        await client.get(
            "/api/v1/calendar/events",
            headers=hdr_outsider,
            params={"workspace_id": str(ws_id)},
        )
    ).status_code == 404

    # DST-safe calendar query succeeds for owner (can_edit=True) and author (can_edit=False)
    cal_owner = await client.get(
        "/api/v1/calendar/events",
        headers=hdr_owner,
        params={
            "start": (start - timedelta(days=1)).isoformat(),
            "end": (end + timedelta(days=5)).isoformat(),
            "workspace_id": str(ws_id),
            "timezone": "America/New_York",
        },
    )
    assert cal_owner.status_code == 200
    assert cal_owner.json()["items"][0]["can_edit_schedule"] is True

    cal_author = await client.get(
        "/api/v1/calendar/events",
        headers=hdr_author,
        params={
            "start": (start - timedelta(days=1)).isoformat(),
            "end": (end + timedelta(days=5)).isoformat(),
            "workspace_id": str(ws_id),
        },
    )
    assert cal_author.status_code == 200
    assert cal_author.json()["items"][0]["can_edit_schedule"] is False

    # Missing If-Match -> 428 PRECONDITION_REQUIRED
    missing_etag = await client.patch(
        f"/api/v1/campaigns/{cid}/schedule",
        headers=hdr_owner,
        json={
            "start_at": start.isoformat(),
            "deadline": (dl + timedelta(days=1)).isoformat(),
            "end_at": (end + timedelta(days=1)).isoformat(),
        },
    )
    assert missing_etag.status_code == 428
    assert missing_etag.json()["error"]["code"] == "PRECONDITION_REQUIRED"

    # Author & outsider schedule RBAC
    assert (
        await client.patch(
            f"/api/v1/campaigns/{cid}/schedule",
            headers={**hdr_author, "If-Match": etag_v1},
            json={
                "start_at": start.isoformat(),
                "deadline": dl.isoformat(),
                "end_at": end.isoformat(),
            },
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/campaigns/{cid}/schedule",
            headers={**hdr_outsider, "If-Match": etag_v1},
            json={
                "start_at": start.isoformat(),
                "deadline": dl.isoformat(),
                "end_at": end.isoformat(),
            },
        )
    ).status_code == 404

    # Real concurrent race: 2 simultaneous PATCH requests with etag_v1 -> 1x 200 + 1x 409 CONFLICT!
    payload_a = {
        "start_at": start.isoformat(),
        "deadline": (dl + timedelta(days=1)).isoformat(),
        "end_at": (end + timedelta(days=1)).isoformat(),
    }
    payload_b = {
        "start_at": start.isoformat(),
        "deadline": (dl + timedelta(days=2)).isoformat(),
        "end_at": (end + timedelta(days=2)).isoformat(),
    }
    res_a, res_b = await asyncio.gather(
        client.patch(
            f"/api/v1/campaigns/{cid}/schedule",
            headers={**hdr_owner, "If-Match": etag_v1},
            json=payload_a,
        ),
        client.patch(
            f"/api/v1/campaigns/{cid}/schedule",
            headers={**hdr_owner, "If-Match": etag_v1},
            json=payload_b,
        ),
    )
    statuses = sorted([res_a.status_code, res_b.status_code])
    assert statuses == [200, 409]
    winner = res_a if res_a.status_code == 200 else res_b
    loser = res_b if res_a.status_code == 200 else res_a

    assert winner.json()["version"] == 2
    assert winner.headers["etag"] == f'W/"campaign-{cid}-v2"'
    assert loser.json()["error"]["code"] == "SCHEDULE_CONFLICT"
    assert loser.headers["etag"] == f'W/"campaign-{cid}-v2"'
    detail_fields = {d["field"]: d["message"] for d in loser.json()["error"]["details"]}
    assert detail_fields["version"] == "2"

    # Notification table assertions + duplicate dedupe guard
    async with factory() as session:
        notifs = (
            (await session.execute(select(Notification).where(Notification.workspace_id == ws_id)))
            .scalars()
            .all()
        )
        assert {n.user_id for n in notifs} == {author_id}
        assert len(notifs) == 2  # v1 create open + v2 schedule update
        assert outsider_id not in {n.user_id for n in notifs}

        # Repeating same dedupe_key is a safe no-op thanks to partial unique index
        repo = CampaignRepository()
        inserted_dup = await repo.insert_notifications_deduped(
            session,
            scope=AccessScope(actor_id=owner_id, workspace_id=ws_id, workspace_role="reviewer"),
            rows=[
                {
                    "user_id": author_id,
                    "event_type": "campaign.schedule_updated",
                    "title": "Duplicate",
                    "body": "Should be ignored",
                    "dedupe_key": f"campaign.schedule:{cid}:v2",
                }
            ],
        )
        assert inserted_dup == 0

        # Audit logs persisted BOTH success and conflict events
        audits = (
            (await session.execute(select(AuditLog.event_type).where(AuditLog.resource_id == cid)))
            .scalars()
            .all()
        )
        assert "campaign.created" in audits
        assert "campaign.schedule_updated" in audits
        assert "campaign.schedule_conflict" in audits

    # RFC 5545 .ics export escaping & headers
    ics_resp = await client.get(
        "/api/v1/calendar/export.ics",
        headers=hdr_author,
        params={
            "start": (start - timedelta(days=1)).isoformat(),
            "end": (end + timedelta(days=5)).isoformat(),
            "workspace_id": str(ws_id),
        },
    )
    assert ics_resp.status_code == 200
    assert ics_resp.headers["content-type"].startswith("text/calendar")
    body_text = ics_resp.text
    assert "BEGIN:VCALENDAR" in body_text
    assert "BEGIN:VEVENT" in body_text
    assert r"Race Round\; Safe\, Test" in body_text
    assert "END:VCALENDAR" in body_text
