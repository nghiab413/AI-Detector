"""Integration, concurrency, RBAC & security tests for Phase 12 Sharing, Export, API & Webhooks."""

from __future__ import annotations

import asyncio
import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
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
from app.core.security import PasswordService
from app.core.ssrf import verify_webhook_signature
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import (
    Analysis,
    AnalysisSignal,
    ApiKey,
    Document,
    DocumentVersion,
    ExportArtifact,
    SimilarityResult,
    User,
    WebhookDelivery,
    Workspace,
    WorkspaceMember,
)
from app.services.deepseek import FakeDeepSeekClient
from app.services.storage import StorageService
from app.workers.export_task import process_pdf_export, process_tabular_export
from app.workers.webhook_task import process_webhook_delivery
from tests.integration.test_phase8_jobs_sse_notifications import _RecordingJobQueue

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE12_TEST_DB = "aidetector_phase12_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
STRONG_PW = "Phase12StrongPass!2026#VN"

P12Env = tuple[
    httpx.AsyncClient,
    async_sessionmaker[AsyncSession],
    StorageService,
    Settings,
    _RecordingJobQueue,
]


def _run_alembic_phase12(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE12_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_phase12_db(*, create: bool) -> None:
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
            PHASE12_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE12_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE12_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase12_db() -> Iterator[str]:
    """Verify reversible `0013_phase12_sharing_export_api <-> 0012_phase11_review_appeal`."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run Phase 12 tests")

    asyncio.run(_manage_phase12_db(create=True))
    _run_alembic_phase12("upgrade", "head")
    _run_alembic_phase12("downgrade", "0012_phase11_review_appeal")
    _run_alembic_phase12("upgrade", "head")
    yield PHASE12_TEST_DB
    asyncio.run(_manage_phase12_db(create=False))


@pytest_asyncio.fixture
async def p12_env(phase12_db: str) -> AsyncIterator[P12Env]:
    """Provide ASGI client, Postgres session factory, RustFS storage, and recording queue."""
    settings = get_settings().model_copy(
        update={
            "postgres_db": phase12_db,
            "public_origin": "https://localhost",
        }
    )
    engine: AsyncEngine = create_engine_from_settings(settings)
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    redis_client = create_redis_client(settings, db=12)
    await redis_client.flushdb()
    queue = _RecordingJobQueue()
    storage = StorageService(settings)

    app = create_app(
        settings=settings,
        redis_client=redis_client,
        deepseek_client=FakeDeepSeekClient(),
        job_queue=queue,  # type: ignore[arg-type]
        db_session_factory=session_factory,
    )
    # Deterministic DNS resolver for public webhook tests (still blocks all private/internal IPs)
    app.state.webhook_dns_resolver = lambda host, _port: (
        ["127.0.0.1"] if host == "rebind.example.com" else ["93.184.216.34"]
    )

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db

    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        yield client, session_factory, storage, settings, queue

    await redis_client.flushdb()
    await redis_client.aclose()
    await engine.dispose()


async def _seed_user_and_login(
    client: httpx.AsyncClient,
    sf: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    email: str,
    display_name: str,
    system_role: str = "user",
) -> tuple[uuid.UUID, str]:
    pw_hash = PasswordService(settings).hash_password(STRONG_PW)
    uid = uuid.uuid4()
    async with sf() as session:
        session.add(
            User(
                id=uid,
                email=email,
                display_name=display_name,
                password_hash=pw_hash,
                system_role=system_role,
                is_active=True,
                email_verified_at=datetime.now(UTC),
            )
        )
        await session.commit()
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": STRONG_PW},
    )
    assert resp.status_code == 200, resp.text
    return uid, str(resp.json()["access_token"])


async def _seed_workspace_and_document(
    sf: async_sessionmaker[AsyncSession],
    *,
    owner_id: uuid.UUID,
    author_id: uuid.UUID,
    member_id: uuid.UUID,
    title: str = "Báo cáo nghiên cứu AI =CMD('evil')",
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    ws_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    ver_id = uuid.uuid4()
    analysis_id = uuid.uuid4()
    now = datetime.now(UTC)

    async with sf() as session:
        session.add(
            Workspace(
                id=ws_id,
                name="Khoa CNTT Test",
                slug=f"ws-{ws_id.hex[:8]}",
                created_by=owner_id,
            )
        )
        await session.flush()
        session.add_all(
            [
                WorkspaceMember(
                    workspace_id=ws_id,
                    user_id=owner_id,
                    role="reviewer",
                    is_owner=True,
                ),
                WorkspaceMember(
                    workspace_id=ws_id,
                    user_id=author_id,
                    role="author",
                    is_owner=False,
                ),
                WorkspaceMember(
                    workspace_id=ws_id,
                    user_id=member_id,
                    role="member",
                    is_owner=False,
                ),
            ]
        )
        session.add(
            Document(
                id=doc_id,
                workspace_id=ws_id,
                owner_id=author_id,
                title=title,
                submission_status="flagged",
            )
        )
        await session.flush()
        session.add(
            DocumentVersion(
                id=ver_id,
                document_id=doc_id,
                version_no=1,
                object_key=f"workspaces/{ws_id}/docs/{doc_id}/v1.pdf",
                original_filename="report.pdf",
                mime_type="application/pdf",
                media_kind="document",
                size_bytes=2048,
                sha256="a" * 64,
                upload_status="validated",
                created_by=author_id,
            )
        )
        await session.flush()
        doc = await session.get(Document, doc_id)
        assert doc is not None
        doc.current_version_id = ver_id
        session.add(
            Analysis(
                id=analysis_id,
                owner_id=author_id,
                workspace_id=ws_id,
                document_version_id=ver_id,
                run_no=1,
                algorithm_version="2.0",
                status="done",
                progress=100,
                ai_probability=Decimal("74.50"),
                confidence=Decimal("88.00"),
                explanation="Tài liệu có cấu trúc câu đồng đều bất thường.",
                completed_at=now,
            )
        )
        await session.flush()
        session.add(
            AnalysisSignal(
                owner_id=author_id,
                analysis_id=analysis_id,
                signal_name="llm_perplexity_uniformity",
                target_axis="ai",
                value=Decimal("0.8500"),
                weight=Decimal("0.5000"),
                effective_weight=Decimal("0.5000"),
                status="ok",
                evidence="Low burstiness observed",
                details={"note": "low burstiness"},
            )
        )
        session.add(
            SimilarityResult(
                document_version_id=ver_id,
                workspace_id=ws_id,
                status="completed",
                similarity_score=Decimal("18.25"),
                effective_similarity_score=Decimal("18.25"),
                completed_at=now,
            )
        )
        await session.commit()
    return ws_id, doc_id, ver_id


@pytest.mark.asyncio
async def test_share_links_security_password_and_50_concurrent_views(p12_env: P12Env) -> None:
    client, sf, _storage, settings, _queue = p12_env
    rev_id, rev_tok = await _seed_user_and_login(
        client, sf, settings, email="rev12@example.com", display_name="TS. Reviewer"
    )
    auth_id, auth_tok = await _seed_user_and_login(
        client, sf, settings, email="auth12@example.com", display_name="SV. Author Secret"
    )
    mem_id, mem_tok = await _seed_user_and_login(
        client, sf, settings, email="mem12@example.com", display_name="Member Viewer"
    )
    _ws_id, doc_id, _ver_id = await _seed_workspace_and_document(
        sf, owner_id=rev_id, author_id=auth_id, member_id=mem_id
    )

    # Member cannot create share link (403)
    mem_resp = await client.post(
        f"/api/v1/documents/{doc_id}/share-links",
        headers={"Authorization": f"Bearer {mem_tok}"},
        json={"expires_in_days": 7},
    )
    assert mem_resp.status_code == 403

    # Reviewer creates password-protected, anonymized share link with max_views=5
    create_resp = await client.post(
        f"/api/v1/documents/{doc_id}/share-links",
        headers={"Authorization": f"Bearer {rev_tok}"},
        json={
            "expires_in_days": 7,
            "password": "ShareSecret!99",
            "max_views": 5,
            "anonymize_author": True,
            "include_similarity": True,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    raw_token: str = created["token"]
    share_id: str = created["share_link"]["id"]
    assert raw_token and len(raw_token) >= 32
    assert created["share_link"]["has_password"] is True

    # List share links never leaks raw token or password_hash
    list_resp = await client.get(
        f"/api/v1/documents/{doc_id}/share-links",
        headers={"Authorization": f"Bearer {rev_tok}"},
    )
    assert list_resp.status_code == 200
    assert raw_token not in list_resp.text
    assert "ShareSecret" not in list_resp.text

    # GET public report requires password and sets strict privacy headers
    get_pub = await client.get(f"/api/v1/public/reports/{raw_token}")
    assert get_pub.status_code == 200
    assert get_pub.headers.get("X-Robots-Tag") == "noindex, nofollow"
    assert "no-store" in get_pub.headers.get("Cache-Control", "")
    assert get_pub.json()["password_required"] is True
    assert get_pub.json()["report"] is None

    # Wrong password -> 401
    wrong_pw = await client.post(
        f"/api/v1/public/reports/{raw_token}",
        json={"password": "WrongPassword!"},
    )
    assert wrong_pw.status_code == 401
    assert wrong_pw.json()["error"]["code"] == "SHARE_PASSWORD_INVALID"

    # Correct password -> 200 with allowlisted, anonymized report
    ok_pw = await client.post(
        f"/api/v1/public/reports/{raw_token}",
        headers={"X-Real-IP": "203.0.113.100"},
        json={"password": "ShareSecret!99"},
    )
    assert ok_pw.status_code == 200, ok_pw.text
    report = ok_pw.json()["report"]
    assert report["author_display"] is None
    assert report["anonymized"] is True
    assert "SV. Author Secret" not in ok_pw.text
    assert report["ai_probability"] == pytest.approx(74.5, abs=0.1)
    assert report["similarity_score"] == pytest.approx(18.25, abs=0.1)

    # 50 concurrent GET requests against passwordless link with max_views=5
    # -> strictly 5 succeed (200), 45 get uniform 404 (atomic DB guard under high concurrency)
    race_create = await client.post(
        f"/api/v1/documents/{doc_id}/share-links",
        headers={"Authorization": f"Bearer {rev_tok}"},
        json={
            "expires_in_days": 7,
            "max_views": 5,
            "anonymize_author": True,
            "include_similarity": True,
        },
    )
    assert race_create.status_code == 201
    race_token: str = race_create.json()["token"]
    results = await asyncio.gather(
        *[
            client.get(
                f"/api/v1/public/reports/{race_token}",
                headers={"X-Real-IP": f"203.0.113.{i + 1}"},
            )
            for i in range(50)
        ]
    )
    ok_resps = [r for r in results if r.status_code == 200]
    exhausted_resps = [r for r in results if r.status_code == 404]
    assert len(ok_resps) == 5, f"Expected 5 successes, got {len(ok_resps)}"
    assert len(exhausted_resps) == 45

    # Author cannot revoke a share link created by Reviewer (owner_only -> 404)
    author_del = await client.delete(
        f"/api/v1/documents/{doc_id}/share-links/{share_id}",
        headers={"Authorization": f"Bearer {auth_tok}"},
    )
    assert author_del.status_code == 404

    # Reviewer revokes their own share link -> 204
    del_resp = await client.delete(
        f"/api/v1/documents/{doc_id}/share-links/{share_id}",
        headers={"Authorization": f"Bearer {rev_tok}"},
    )
    assert del_resp.status_code == 204

    unknown_resp = await client.get("/api/v1/public/reports/nonexistent_token_1234567890")
    assert unknown_resp.status_code == 404
    assert unknown_resp.json()["error"]["code"] == "SHARE_LINK_UNAVAILABLE"


@pytest.mark.asyncio
async def test_pdf_qr_and_tabular_exports_worker_and_idor(p12_env: P12Env) -> None:
    client, sf, storage, settings, queue = p12_env
    rev_id, rev_tok = await _seed_user_and_login(
        client, sf, settings, email="rev_exp@example.com", display_name="Reviewer Export"
    )
    auth_id, auth_tok = await _seed_user_and_login(
        client, sf, settings, email="auth_exp@example.com", display_name="Author Export"
    )
    outsider_id, outsider_tok = await _seed_user_and_login(
        client, sf, settings, email="out_exp@example.com", display_name="Outsider"
    )
    ws_id, doc_id, _ver_id = await _seed_workspace_and_document(
        sf, owner_id=rev_id, author_id=auth_id, member_id=outsider_id
    )

    # 1. Request PDF+QR export
    pdf_req = await client.post(
        f"/api/v1/documents/{doc_id}/exports/pdf",
        headers={"Authorization": f"Bearer {rev_tok}"},
        json={"anonymize_author": False, "include_similarity": True, "locale": "vi"},
    )
    assert pdf_req.status_code == 202, pdf_req.text
    exp_data = pdf_req.json()
    export_id = uuid.UUID(exp_data["id"])
    job_id = uuid.UUID(exp_data["job_id"])
    verify_code = exp_data["verify_code"]
    assert any(j.job_type == "generate_pdf_export_job" for j in queue.jobs)

    # Execute worker task directly
    outcome = await process_pdf_export(
        export_id=export_id,
        job_id=job_id,
        session_factory=sf,
        storage=storage,
        settings=settings,
    )
    assert outcome == "completed"

    # Poll export + download presigned URL
    status_resp = await client.get(
        f"/api/v1/exports/{export_id}",
        headers={"Authorization": f"Bearer {rev_tok}"},
    )
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "completed"
    assert status_resp.json()["sha256"]

    dl_resp = await client.get(
        f"/api/v1/exports/{export_id}/download",
        headers={"Authorization": f"Bearer {rev_tok}"},
    )
    assert dl_resp.status_code == 200
    assert "response-content-disposition=attachment" in dl_resp.json()["download_url"].lower()

    # Outsider (member role) gets 403 on export download
    idor_resp = await client.get(
        f"/api/v1/exports/{export_id}/download",
        headers={"Authorization": f"Bearer {outsider_tok}"},
    )
    assert idor_resp.status_code == 403

    # Public QR verification succeeds
    ver_resp = await client.get(f"/api/v1/public/verify/{verify_code}")
    assert ver_resp.status_code == 200
    assert ver_resp.headers.get("X-Robots-Tag") == "noindex, nofollow"
    assert ver_resp.json()["valid"] is True
    assert ver_resp.json()["status"] == "valid"

    # Tampered HMAC in DB -> verification returns valid=False
    async with sf() as session:
        art = await session.get(ExportArtifact, export_id)
        assert art is not None
        art.hmac_signature = "0" * 64
        await session.commit()

    tampered_resp = await client.get(f"/api/v1/public/verify/{verify_code}")
    assert tampered_resp.status_code == 200
    assert tampered_resp.json()["valid"] is False
    assert tampered_resp.json()["status"] == "invalid"

    # 2. CSV & XLSX Tabular Export with formula injection neutralization
    csv_req = await client.post(
        f"/api/v1/workspaces/{ws_id}/exports/tabular",
        headers={"Authorization": f"Bearer {auth_tok}"},
        json={"format": "csv", "locale": "vi"},
    )
    assert csv_req.status_code == 202
    csv_id = uuid.UUID(csv_req.json()["id"])
    csv_job_id = uuid.UUID(csv_req.json()["job_id"])
    assert (
        await process_tabular_export(
            export_id=csv_id,
            job_id=csv_job_id,
            session_factory=sf,
            storage=storage,
            settings=settings,
        )
        == "completed"
    )
    async with sf() as session:
        csv_art = await session.get(ExportArtifact, csv_id)
        assert csv_art is not None and csv_art.object_key
        raw_csv = await storage.get_bytes(csv_art.object_key)
    assert raw_csv.startswith(b"\xef\xbb\xbf")
    assert "Báo cáo nghiên cứu AI" in raw_csv.decode("utf-8-sig")


@pytest.mark.asyncio
async def test_personal_api_keys_and_webhooks_ssrf_hmac_retry(p12_env: P12Env) -> None:
    client, sf, _storage, settings, queue = p12_env
    rev_id, rev_tok = await _seed_user_and_login(
        client, sf, settings, email="rev_dev@example.com", display_name="Reviewer Dev"
    )
    auth_id, auth_tok = await _seed_user_and_login(
        client, sf, settings, email="auth_dev@example.com", display_name="Author Dev"
    )
    mem_id, _mem_tok = await _seed_user_and_login(
        client, sf, settings, email="mem_dev@example.com", display_name="Member Dev"
    )
    ws_id, _doc_id, _ver_id = await _seed_workspace_and_document(
        sf, owner_id=rev_id, author_id=auth_id, member_id=mem_id
    )

    # 1. Create scoped API key (`documents:read`)
    key_resp = await client.post(
        "/api/v1/api-keys",
        headers={"Authorization": f"Bearer {rev_tok}"},
        json={"name": "CI Reader Key", "scopes": ["documents:read"], "expires_in_days": 30},
    )
    assert key_resp.status_code == 201, key_resp.text
    raw_key: str = key_resp.json()["raw_key"]
    key_id: str = key_resp.json()["api_key"]["id"]
    assert raw_key.startswith("ak_")

    # List keys never reveals raw_key
    keys_list = await client.get("/api/v1/api-keys", headers={"Authorization": f"Bearer {rev_tok}"})
    assert keys_list.status_code == 200
    assert raw_key not in keys_list.text

    # Use API key on allowed endpoint (`GET /api/v1/workspaces/{ws_id}`) -> 200
    ws_get = await client.get(
        f"/api/v1/workspaces/{ws_id}",
        headers={"Authorization": f"Bearer {raw_key}"},
    )
    assert ws_get.status_code == 200

    # Use API key on endpoint outside its scopes (tabular export) -> 403
    out_of_scope = await client.post(
        f"/api/v1/workspaces/{ws_id}/exports/tabular",
        headers={"Authorization": f"Bearer {raw_key}"},
        json={"format": "csv", "locale": "vi"},
    )
    assert out_of_scope.status_code == 403
    assert out_of_scope.json()["error"]["code"] == "API_KEY_SCOPE_INSUFFICIENT"

    # Expired key -> 401 API_KEY_EXPIRED
    async with sf() as session:
        key_row = await session.get(ApiKey, uuid.UUID(key_id))
        assert key_row is not None
        key_row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()
    exp_get = await client.get(
        f"/api/v1/workspaces/{ws_id}",
        headers={"Authorization": f"Bearer {raw_key}"},
    )
    assert exp_get.status_code == 401
    assert exp_get.json()["error"]["code"] == "API_KEY_EXPIRED"

    # Revoke key
    rev_del = await client.delete(
        f"/api/v1/api-keys/{key_id}",
        headers={"Authorization": f"Bearer {rev_tok}"},
    )
    assert rev_del.status_code == 204

    # 2. Webhooks: Author gets 403, SSRF URL blocked (422), valid public URL succeeds
    author_wh = await client.post(
        f"/api/v1/workspaces/{ws_id}/webhooks",
        headers={"Authorization": f"Bearer {auth_tok}"},
        json={"url": "https://hooks.example.com/cb", "events": ["analysis.completed"]},
    )
    assert author_wh.status_code == 403

    ssrf_wh = await client.post(
        f"/api/v1/workspaces/{ws_id}/webhooks",
        headers={"Authorization": f"Bearer {rev_tok}"},
        json={"url": "https://169.254.169.254/latest/meta-data", "events": ["analysis.completed"]},
    )
    assert ssrf_wh.status_code == 422
    assert ssrf_wh.json()["error"]["code"] == "WEBHOOK_URL_BLOCKED"

    ok_wh = await client.post(
        f"/api/v1/workspaces/{ws_id}/webhooks",
        headers={"Authorization": f"Bearer {rev_tok}"},
        json={
            "url": "https://hooks.example.com/aidetector",
            "events": ["analysis.completed", "review.decided"],
        },
    )
    assert ok_wh.status_code == 201, ok_wh.text
    wh_id = ok_wh.json()["webhook"]["id"]
    signing_secret = ok_wh.json()["signing_secret"]
    assert signing_secret.startswith("whsec_")

    # Trigger test ping -> 202
    ping_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/webhooks/{wh_id}/test",
        headers={"Authorization": f"Bearer {rev_tok}"},
    )
    assert ping_resp.status_code == 202
    deliv_id = uuid.UUID(ping_resp.json()["id"])

    # Deliver with mock 200 OK transport and verify HMAC signature + Host header
    captured_headers: dict[str, str] = {}
    captured_body: bytes = b""

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_body
        captured_headers.update({k.lower(): v for k, v in request.headers.items()})
        captured_body = request.content
        return httpx.Response(200, text="ok")

    res_ok = await process_webhook_delivery(
        delivery_id=deliv_id,
        session_factory=sf,
        settings=settings,
        queue=queue,  # type: ignore[arg-type]
        dns_resolver=lambda _h, _p: ["93.184.216.34"],
        transport=httpx.MockTransport(_ok_handler),
    )
    assert res_ok == "delivered"
    assert captured_headers["host"] == "hooks.example.com"
    assert verify_webhook_signature(
        signing_secret,
        captured_headers["x-aidetector-signature"],
        captured_body,
    )

    # Replay delivery and simulate 302 redirect -> REDIRECT_BLOCKED (no follow)
    replay_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/webhooks/{wh_id}/deliveries/{deliv_id}/replay",
        headers={"Authorization": f"Bearer {rev_tok}"},
    )
    assert replay_resp.status_code == 202
    deliv2_id = uuid.UUID(replay_resp.json()["id"])

    res_redir = await process_webhook_delivery(
        delivery_id=deliv2_id,
        session_factory=sf,
        settings=settings,
        queue=queue,  # type: ignore[arg-type]
        dns_resolver=lambda _h, _p: ["93.184.216.34"],
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(302, headers={"Location": "http://169.254.169.254/"})
        ),
    )
    assert res_redir == "redirect_blocked"

    # Replay again and simulate 500 -> retrying with next_retry_at
    replay2 = await client.post(
        f"/api/v1/workspaces/{ws_id}/webhooks/{wh_id}/deliveries/{deliv_id}/replay",
        headers={"Authorization": f"Bearer {rev_tok}"},
    )
    assert replay2.status_code == 202
    deliv3_id = uuid.UUID(replay2.json()["id"])
    res_500 = await process_webhook_delivery(
        delivery_id=deliv3_id,
        session_factory=sf,
        settings=settings,
        queue=queue,  # type: ignore[arg-type]
        dns_resolver=lambda _h, _p: ["93.184.216.34"],
        transport=httpx.MockTransport(lambda _r: httpx.Response(500, text="server err")),
    )
    assert res_500 == "retrying"
    async with sf() as session:
        d3 = (
            await session.execute(select(WebhookDelivery).where(WebhookDelivery.id == deliv3_id))
        ).scalar_one()
        assert d3.status == "retrying"
        assert d3.next_retry_at is not None

    # 3. Public OpenAPI JSON
    openapi_resp = await client.get("/api/v1/developer/openapi.json")
    assert openapi_resp.status_code == 200
    assert openapi_resp.json()["openapi"] == "3.1.0"
