"""Integration tests for Phase 9 AI-only v2, EXIF redaction, thresholds, Advisor & Compare."""

import asyncio
import io
import os
import subprocess
import uuid
import zipfile
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, patch

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from PIL import ExifTags, Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import create_redis_client
from app.core.security import PasswordService
from app.db.session import create_engine_from_settings, get_db_session
from app.forensics.base import SignalResult
from app.main import create_app
from app.models import (
    AuditLog,
    Document,
    Notification,
    RevisionSuggestion,
    User,
    WorkspaceMember,
)
from app.services.deepseek import DeepSeekUpstreamError, FakeDeepSeekClient
from app.services.queue import JobQueueService
from app.services.storage import StorageService
from app.workers.ai_pipeline import PipelineOutcome
from app.workers.document_task import process_document_version_validation
from app.workers.scan_task import process_document_scan
from tests.integration.test_phase8_jobs_sse_notifications import (
    _RecordingJobQueue,
    _route_through_edge,
)

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE9_TEST_DB = "aidetector_phase9_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
STRONG_PW = "Phase9StrongPass!2026#VN"


_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _make_rich_docx(body_paragraphs: list[str]) -> bytes:
    """Construct a valid minimal DOCX containing custom text paragraphs."""
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        + "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in body_paragraphs)
        + "</w:body></w:document>"
    )
    rels_type = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            f'ContentType="{_DOCX_MIME}.main+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rels_type}" Target="word/document.xml"/>'
            "</Relationships>",
        )
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def _make_gps_jpeg() -> bytes:
    img = Image.new("RGB", (256, 256), color=(90, 130, 175))
    exif = Image.Exif()
    exif[ExifTags.Base.Make] = "Sony"
    exif[ExifTags.Base.Model] = "ILCE-7M4"
    exif[ExifTags.Base.Software] = "Photoshop Desktop"
    exif[ExifTags.Base.BodySerialNumber] = "SN-PHASE9-GPS"
    exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
    exif_ifd[ExifTags.Base.LensModel] = "FE 35mm F1.4 GM"
    gps_ifd = exif.get_ifd(ExifTags.IFD.GPSInfo)
    gps_ifd[2] = (21.0, 1.0, 42.0)
    gps_ifd[4] = (105.0, 51.0, 0.0)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif, quality=92)
    return buf.getvalue()


def _run_alembic_phase9(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE9_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_phase9_db(*, create: bool) -> None:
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
            PHASE9_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE9_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE9_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase9_db() -> Iterator[str]:
    """Verify reversible `0010_phase9_ai_core_v2 <-> 0009_phase8_jobs_notifications` migration."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run Phase 9 tests")

    asyncio.run(_manage_phase9_db(create=True))
    _run_alembic_phase9("upgrade", "head")
    _run_alembic_phase9("downgrade", "0009_phase8_jobs_notifications")
    _run_alembic_phase9("upgrade", "head")
    try:
        yield PHASE9_TEST_DB
    finally:
        asyncio.run(_manage_phase9_db(create=False))


def _phase9_settings(**overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": PHASE9_TEST_DB,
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
        "files_presign_rate_limit": 500,
        "analyses_rerun_rate_limit": 50,
        "campaign_batch_rerun_max_docs": 2,
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


@pytest_asyncio.fixture
async def phase9_env(
    phase9_db: str,
) -> AsyncIterator[
    tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ]
]:
    """Provide API client, Postgres factory, Redis DB 9, StorageService & FakeQueue."""
    settings = _phase9_settings()
    engine: AsyncEngine = create_engine_from_settings(settings, database_override=phase9_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=9)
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
    storage: StorageService = app.state.storage_service
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        try:
            yield client, factory, storage, settings, fake_queue, redis
        finally:
            await redis.flushdb()
            await redis.aclose()
            await engine.dispose()


async def _create_user_and_login(
    client: httpx.AsyncClient,
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    prefix: str,
    system_role: str = "user",
    client_ip: str = "198.51.100.90",
) -> tuple[uuid.UUID, dict[str, str]]:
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
                role=system_role,
                system_role=system_role,
                status="active",
                is_active=True,
                locale="vi",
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
    return uid, {"Authorization": f"Bearer {token}", "X-Forwarded-For": client_ip}


async def _setup_workspace_and_campaign(
    client: httpx.AsyncClient,
    factory: async_sessionmaker[AsyncSession],
    *,
    hdr_owner: dict[str, str],
    members: list[tuple[uuid.UUID, str]],
    auto_scan: bool = True,
    ai_flag_threshold: int = 70,
) -> tuple[str, str]:
    ws_resp = await client.post(
        "/api/v1/workspaces",
        headers=hdr_owner,
        json={"name": f"WS Phase9 {uuid.uuid4().hex[:6]}", "workspace_type": "department"},
    )
    assert ws_resp.status_code == 201
    ws_id = str(ws_resp.json()["id"])

    async with factory() as session:
        for uid, role in members:
            session.add(
                WorkspaceMember(
                    workspace_id=uuid.UUID(ws_id), user_id=uid, role=role, is_owner=False
                )
            )
        await session.commit()

    now = datetime.now(UTC)
    cmp_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns",
        headers=hdr_owner,
        json={
            "title": f"Campaign P9 {uuid.uuid4().hex[:5]}",
            "status": "open",
            "start_at": (now - timedelta(days=1)).isoformat(),
            "deadline": (now + timedelta(days=5)).isoformat(),
            "end_at": (now + timedelta(days=7)).isoformat(),
            "allowed_mime_types": [
                "image/jpeg",
                "image/png",
                "application/pdf",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ],
            "auto_scan": auto_scan,
            "ai_flag_threshold": ai_flag_threshold,
            "allow_resubmission": True,
            "max_resubmissions": 10,
        },
    )
    assert cmp_resp.status_code == 201, cmp_resp.text
    return ws_id, str(cmp_resp.json()["id"])


async def _upload_and_validate_slot(
    client: httpx.AsyncClient,
    *,
    factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    redis: object,
    fake_queue: _RecordingJobQueue,
    ws_id: str,
    campaign_id: str,
    headers: dict[str, str],
    filename: str,
    content_type: str,
    payload: bytes,
) -> tuple[str, str]:
    init_r = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=headers,
        json={
            "campaign_id": campaign_id,
            "files": [
                {"filename": filename, "content_type": content_type, "size_bytes": len(payload)}
            ],
        },
    )
    assert init_r.status_code == 201, init_r.text
    slot = init_r.json()["items"][0]
    edge_url, pub_host = _route_through_edge(str(slot["upload_url"]))
    async with httpx.AsyncClient(verify=False) as edge:  # noqa: S501
        put_r = await edge.put(
            edge_url, content=payload, headers={**slot["headers"], "Host": pub_host}
        )
        assert put_r.status_code in (200, 201, 204)

    comp = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/{slot['document_id']}/versions/complete",
        headers=headers,
        json={"version_id": slot["version_id"]},
    )
    assert comp.status_code == 202
    jobs_resp = await client.get("/api/v1/jobs?limit=50", headers=headers)
    val_job = next(j for j in jobs_resp.json()["items"] if j["resource_id"] == slot["version_id"])
    val_job_id = str(val_job["id"])

    res = await process_document_version_validation(
        version_id=uuid.UUID(str(slot["version_id"])),
        session_factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
        job_id=uuid.UUID(val_job_id),
    )
    assert res == "validated"
    return str(slot["document_id"]), str(slot["version_id"])


@pytest.mark.asyncio
async def test_phase9_image_exif_redaction_ela_access_and_admin_audit(
    phase9_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ],
) -> None:
    """Verify Author vs Reviewer EXIF redaction, ELA download, 403/404 & Admin audit."""
    client, factory, storage, settings, fake_queue, redis = phase9_env
    _, hdr_rev = await _create_user_and_login(
        client, factory, settings, prefix="p9_rev", client_ip="198.51.100.1"
    )
    auth1_id, hdr_auth1 = await _create_user_and_login(
        client, factory, settings, prefix="p9_auth1", client_ip="198.51.100.2"
    )
    auth2_id, hdr_auth2 = await _create_user_and_login(
        client, factory, settings, prefix="p9_auth2", client_ip="198.51.100.3"
    )
    mem_id, hdr_mem = await _create_user_and_login(
        client, factory, settings, prefix="p9_mem", client_ip="198.51.100.4"
    )
    admin_id, hdr_admin = await _create_user_and_login(
        client,
        factory,
        settings,
        prefix="p9_admin",
        system_role="admin",
        client_ip="198.51.100.5",
    )

    ws_id, cmp_id = await _setup_workspace_and_campaign(
        client,
        factory,
        hdr_owner=hdr_rev,
        members=[(auth1_id, "author"), (auth2_id, "author"), (mem_id, "member")],
    )
    doc_id, ver_id = await _upload_and_validate_slot(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_id,
        campaign_id=cmp_id,
        headers=hdr_auth1,
        filename="camera.jpg",
        content_type="image/jpeg",
        payload=_make_gps_jpeg(),
    )

    scan_res = await process_document_scan(
        version_id=uuid.UUID(ver_id),
        session_factory=factory,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
        storage=storage,
        deepseek_client=FakeDeepSeekClient(),
    )
    assert scan_res == "completed"

    # Author sees analysis & redacted EXIF (GPS/serial stripped)
    hist = await client.get(
        f"/api/v1/documents/{doc_id}/versions/{ver_id}/analyses", headers=hdr_auth1
    )
    assert hist.status_code == 200, hist.text
    runs = hist.json()["items"]
    assert len(runs) == 1
    run1 = runs[0]
    assert "manipulation_probability" not in run1
    assert run1["run_no"] == 1
    assert run1["exif_tree"]["has_exif"] is True
    assert run1["exif_tree"]["sensitive_redacted"] is True
    assert run1["exif_tree"]["sensitive"] == {}
    analysis_id = str(run1["id"])

    # Reviewer sees full GPS & serial + ELA URL signed for doc owner's derived prefix
    rev_get = await client.get(f"/api/v1/analyses/{analysis_id}", headers=hdr_rev)
    assert rev_get.status_code == 200
    rev_body = rev_get.json()
    assert rev_body["exif_tree"]["sensitive_redacted"] is False
    assert "SN-PHASE9-GPS" in str(rev_body["exif_tree"]["sensitive"])
    assert len(rev_body["artifacts"]) >= 1
    ela_url, ela_host = _route_through_edge(str(rev_body["artifacts"][0]["url"]))
    async with httpx.AsyncClient(verify=False) as edge:  # noqa: S501
        img_resp = await edge.get(ela_url, headers={"Host": ela_host})
        assert img_resp.status_code == 200
        assert img_resp.headers.get("content-type", "").startswith("image/png")

    # Author2 gets 404 anti-IDOR; Member gets 403 Forbidden
    assert (
        await client.get(f"/api/v1/analyses/{analysis_id}", headers=hdr_auth2)
    ).status_code == 404
    assert (await client.get(f"/api/v1/analyses/{analysis_id}", headers=hdr_mem)).status_code == 403

    # System Admin read succeeds AND records mandatory immutable audit log
    admin_get = await client.get(f"/api/v1/analyses/{analysis_id}", headers=hdr_admin)
    assert admin_get.status_code == 200
    assert "SN-PHASE9-GPS" in str(admin_get.json()["exif_tree"]["sensitive"])
    async with factory() as session:
        audit_row = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.actor_user_id == admin_id,
                    AuditLog.event_type == "admin.read_submission_content",
                    AuditLog.resource_id == uuid.UUID(analysis_id),
                )
            )
        ).scalar_one_or_none()
        assert audit_row is not None


@pytest.mark.asyncio
async def test_phase9_campaign_threshold_boundary_and_revision_advisor_safety(
    phase9_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ],
) -> None:
    """Verify 69.99->pending_review, 70.00/70.01->flagged, Revision Advisor & DeepSeek fallback."""
    client, factory, storage, settings, fake_queue, redis = phase9_env
    rev_id, hdr_rev = await _create_user_and_login(
        client, factory, settings, prefix="t_rev", client_ip="198.51.100.11"
    )
    auth_id, hdr_auth = await _create_user_and_login(
        client, factory, settings, prefix="t_auth", client_ip="198.51.100.12"
    )
    ws_id, cmp_id = await _setup_workspace_and_campaign(
        client,
        factory,
        hdr_owner=hdr_rev,
        members=[(auth_id, "author")],
        auto_scan=False,
        ai_flag_threshold=70,
    )

    ai_docx = _make_rich_docx(
        [
            "In conclusion, moreover, furthermore artificial intelligence plays a crucial role.",
            "Additionally, consequently, it is important to note the seamless integration.",
        ]
        * 5
    )

    def _fake_outcome(prob: float) -> PipelineOutcome:
        return PipelineOutcome(
            content_sha256="c" * 64,
            ai_probability=prob,
            confidence=82.5,
            verdict_level="high" if prob >= 70.0 else "medium",
            signals=[
                SignalResult(
                    signal_name="txt_template_markers",
                    display_name="Template",
                    target_axis="ai",
                    value=prob / 100.0,
                    weight=0.5,
                    effective_weight=1.0,
                    status="ok",
                    evidence="Synthetic test signal",
                )
            ],
            explanation="Ước lượng xác suất hỗ trợ đánh giá.",
            remediation=[],
            limitations=["Chỉ là ước lượng."],
            suspicious_spans=[
                {
                    "start": 0,
                    "end": 65,
                    "quote": "In conclusion, artificial intelligence plays a crucial role.",
                    "score": 0.85,
                    "reason": "Cụm nối khuôn mẫu",
                    "severity": "high",
                }
            ],
            derived_artifacts=[],
            exif_tree_json=None,
            ela_artifact_key=None,
            extracted_doc_meta_json={"format": "docx", "word_count": 120},
            model_used="deepseek-chat-fake",
            revision_advisories=[],
        )

    for score_val, expected_status in [
        (69.99, "pending_review"),
        (70.00, "flagged"),
        (70.01, "flagged"),
    ]:
        boundary_docx = _make_rich_docx(
            [
                f"In conclusion, moreover, furthermore sample {score_val} plays a crucial role.",
                f"Additionally, consequently, note seamless integration for case {score_val}.",
            ]
            * 5
        )
        doc_id, ver_id = await _upload_and_validate_slot(
            client,
            factory=factory,
            storage=storage,
            settings=settings,
            redis=redis,
            fake_queue=fake_queue,
            ws_id=ws_id,
            campaign_id=cmp_id,
            headers=hdr_auth,
            filename=f"boundary_{score_val}.docx",
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            payload=boundary_docx,
        )
        # auto_scan=False -> stays pending_review before manual scan
        doc_check = await client.get(
            f"/api/v1/workspaces/{ws_id}/documents/{doc_id}", headers=hdr_auth
        )
        assert doc_check.json()["submission_status"] == "pending_review"

        with patch(
            "app.workers.scan_task.execute_ai_pipeline",
            new=AsyncMock(return_value=_fake_outcome(score_val)),
        ):
            res = await process_document_scan(
                version_id=uuid.UUID(ver_id),
                session_factory=factory,
                settings=settings,
                redis=redis,  # type: ignore[arg-type]
                queue=cast(JobQueueService, fake_queue),
                storage=storage,
                deepseek_client=FakeDeepSeekClient(),
            )
            assert res == "completed"

        after = await client.get(f"/api/v1/workspaces/{ws_id}/documents/{doc_id}", headers=hdr_auth)
        assert after.json()["submission_status"] == expected_status

    # Real pipeline run with failing DeepSeek (503) -> persists fallback Revision Advisor in DB!
    doc_fb, ver_fb = await _upload_and_validate_slot(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_id,
        campaign_id=cmp_id,
        headers=hdr_auth,
        filename="advisor_fallback.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        payload=ai_docx,
    )
    failing_ds = FakeDeepSeekClient(error_to_raise=DeepSeekUpstreamError("503", status_code=503))
    scan_fb = await process_document_scan(
        version_id=uuid.UUID(ver_fb),
        session_factory=factory,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
        storage=storage,
        deepseek_client=failing_ds,
    )
    assert scan_fb == "completed"

    hist = await client.get(
        f"/api/v1/documents/{doc_fb}/versions/{ver_fb}/analyses", headers=hdr_auth
    )
    ana_id = str(hist.json()["items"][0]["id"])
    adv_resp = await client.get(f"/api/v1/analyses/{ana_id}/revision-suggestions", headers=hdr_auth)
    assert adv_resp.status_code == 200
    adv_json = adv_resp.json()
    assert "minh bạch" in adv_json["ethical_notice"].lower()
    assert len(adv_json["items"]) >= 1
    assert all(it["is_fallback"] is True for it in adv_json["items"])
    async with factory() as session:
        rev_rows = (
            (
                await session.execute(
                    select(RevisionSuggestion).where(
                        RevisionSuggestion.analysis_id == uuid.UUID(ana_id)
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(rev_rows) == len(adv_json["items"])

    # Verify Reviewer received `submission.flagged` notification & audit `document.scan_completed`
    async with factory() as session:
        rev_notifs = (
            (await session.execute(select(Notification).where(Notification.user_id == rev_id)))
            .scalars()
            .all()
        )
        assert any(n.event_type == "submission.flagged" for n in rev_notifs)
        assert (
            await session.execute(
                select(AuditLog).where(AuditLog.event_type == "document.scan_completed").limit(1)
            )
        ).scalar_one_or_none() is not None


@pytest.mark.asyncio
async def test_phase9_compare_rerun_idempotency_and_campaign_batch_throttle(
    phase9_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ],
) -> None:
    """Verify v1<->v2 compare, cross-doc IDOR 404, 409 incomplete, Re-run & batch throttle."""
    client, factory, storage, settings, fake_queue, redis = phase9_env
    _, hdr_rev = await _create_user_and_login(
        client, factory, settings, prefix="cmp_rev", client_ip="198.51.100.21"
    )
    auth_id, hdr_auth = await _create_user_and_login(
        client, factory, settings, prefix="cmp_auth", client_ip="198.51.100.22"
    )
    other_id, hdr_other = await _create_user_and_login(
        client, factory, settings, prefix="cmp_oth", client_ip="198.51.100.23"
    )
    mem_id, hdr_mem = await _create_user_and_login(
        client, factory, settings, prefix="cmp_mem", client_ip="198.51.100.24"
    )
    ws_id, cmp_id = await _setup_workspace_and_campaign(
        client,
        factory,
        hdr_owner=hdr_rev,
        members=[(auth_id, "author"), (other_id, "author"), (mem_id, "member")],
        auto_scan=True,
        ai_flag_threshold=70,
    )

    doc_v1_bytes = _make_rich_docx(
        ["In conclusion, furthermore artificial intelligence plays a crucial role in education."]
        * 8
    )
    doc_v2_bytes = _make_rich_docx(
        ["Empirical lab measurement on Tuesday gave 41.2 ms response latency on dataset B."] * 8
    )

    doc_id, v1_id = await _upload_and_validate_slot(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_id,
        campaign_id=cmp_id,
        headers=hdr_auth,
        filename="essay_v1.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        payload=doc_v1_bytes,
    )
    assert (
        await process_document_scan(
            version_id=uuid.UUID(v1_id),
            session_factory=factory,
            settings=settings,
            redis=redis,  # type: ignore[arg-type]
            queue=cast(JobQueueService, fake_queue),
            storage=storage,
            deepseek_client=FakeDeepSeekClient(),
        )
        == "completed"
    )

    # Upload v2 of SAME document
    init_v2 = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/{doc_id}/versions",
        headers=hdr_auth,
        json={
            "filename": "essay_v2.docx",
            "content_type": _DOCX_MIME,
            "size_bytes": len(doc_v2_bytes),
        },
    )
    assert init_v2.status_code == 201
    v2_slot = init_v2.json()
    v2_id = str(v2_slot["version_id"])
    edge_url, pub_host = _route_through_edge(str(v2_slot["upload_url"]))
    async with httpx.AsyncClient(verify=False) as edge:  # noqa: S501
        await edge.put(
            edge_url, content=doc_v2_bytes, headers={**v2_slot["headers"], "Host": pub_host}
        )
    comp_v2 = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/{doc_id}/versions/complete",
        headers=hdr_auth,
        json={"version_id": v2_id},
    )
    assert comp_v2.status_code == 202
    v2_jobs_resp = await client.get("/api/v1/jobs?limit=50", headers=hdr_auth)
    v2_val_job = next(j for j in v2_jobs_resp.json()["items"] if j["resource_id"] == v2_id)
    assert (
        await process_document_version_validation(
            version_id=uuid.UUID(v2_id),
            session_factory=factory,
            storage=storage,
            settings=settings,
            redis=redis,  # type: ignore[arg-type]
            queue=cast(JobQueueService, fake_queue),
            job_id=uuid.UUID(str(v2_val_job["id"])),
        )
        == "validated"
    )

    # Before scanning v2 -> compare returns 409 ANALYSIS_INCOMPLETE
    incomplete_cmp = await client.get(
        f"/api/v1/documents/{doc_id}/compare?v1={v1_id}&v2={v2_id}", headers=hdr_auth
    )
    assert incomplete_cmp.status_code == 409
    assert incomplete_cmp.json()["error"]["code"] == "ANALYSIS_INCOMPLETE"

    # Scan v2 -> compare succeeds with delta_ai & diff_lines!
    assert (
        await process_document_scan(
            version_id=uuid.UUID(v2_id),
            session_factory=factory,
            settings=settings,
            redis=redis,  # type: ignore[arg-type]
            queue=cast(JobQueueService, fake_queue),
            storage=storage,
            deepseek_client=FakeDeepSeekClient(),
        )
        == "completed"
    )

    cmp_ok = await client.get(
        f"/api/v1/documents/{doc_id}/compare?v1={v1_id}&v2={v2_id}", headers=hdr_auth
    )
    assert cmp_ok.status_code == 200, cmp_ok.text
    cmp_body = cmp_ok.json()
    assert cmp_body["similarity_v1"] is None
    assert cmp_body["delta_ai"] == round(
        cmp_body["v2"]["ai_probability"] - cmp_body["v1"]["ai_probability"], 2
    )
    assert len(cmp_body["signals_diff"]) >= 4
    assert any(ln["kind"] in ("add", "remove") for ln in cmp_body["diff_lines"])

    # Same version compare -> 400 COMPARE_SAME_VERSION
    assert (
        await client.get(
            f"/api/v1/documents/{doc_id}/compare?v1={v1_id}&v2={v1_id}", headers=hdr_auth
        )
    ).status_code == 400

    # Upload 2 more docs in same campaign (+ mark 1 final) -> test cross-doc 404 + batch throttle!
    _doc2_id, doc2_v1 = await _upload_and_validate_slot(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_id,
        campaign_id=cmp_id,
        headers=hdr_auth,
        filename="extra2.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        payload=_make_rich_docx(["Unique research sample two measurements."] * 6),
    )
    doc3_id, _ = await _upload_and_validate_slot(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_id,
        campaign_id=cmp_id,
        headers=hdr_auth,
        filename="extra3_final.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        payload=_make_rich_docx(["Final locked thesis notes."] * 6),
    )
    _, _ = await _upload_and_validate_slot(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_id,
        campaign_id=cmp_id,
        headers=hdr_auth,
        filename="extra4.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        payload=_make_rich_docx(["Fourth document for batch cap check."] * 6),
    )
    async with factory() as session:
        d3 = await session.get(Document, uuid.UUID(doc3_id))
        assert d3 is not None
        d3.is_final = True
        await session.commit()

    # Cross-doc IDOR on compare (`doc2_v1` passed to `doc_id`) -> 404
    assert (
        await client.get(
            f"/api/v1/documents/{doc_id}/compare?v1={v1_id}&v2={doc2_v1}", headers=hdr_auth
        )
    ).status_code == 404

    # Re-run RBAC: member -> 403, other author -> 404
    assert (
        await client.post(
            f"/api/v1/documents/{doc_id}/versions/{v1_id}/analyses/rerun", headers=hdr_mem
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/documents/{doc_id}/versions/{v1_id}/analyses/rerun", headers=hdr_other
        )
    ).status_code == 404

    # Re-run v1 -> run_no = 2 queued; double-click returns SAME run_no = 2 & job_id!
    rr1 = await client.post(
        f"/api/v1/documents/{doc_id}/versions/{v1_id}/analyses/rerun",
        headers=hdr_auth,
        json={"output_language": "en"},
    )
    assert rr1.status_code == 202, rr1.text
    rr1_json = rr1.json()
    assert rr1_json["run_no"] == 2

    rr_dup = await client.post(
        f"/api/v1/documents/{doc_id}/versions/{v1_id}/analyses/rerun",
        headers=hdr_auth,
    )
    assert rr_dup.status_code == 202
    assert rr_dup.json()["analysis_id"] == rr1_json["analysis_id"]
    assert rr_dup.json()["job_id"] == rr1_json["job_id"]
    assert rr_dup.json()["run_no"] == 2

    assert (
        await process_document_scan(
            version_id=uuid.UUID(v1_id),
            session_factory=factory,
            settings=settings,
            redis=redis,  # type: ignore[arg-type]
            queue=cast(JobQueueService, fake_queue),
            job_id=uuid.UUID(str(rr1_json["job_id"])),
            storage=storage,
            deepseek_client=FakeDeepSeekClient(),
        )
        == "completed"
    )

    runs_after = (
        await client.get(f"/api/v1/documents/{doc_id}/versions/{v1_id}/analyses", headers=hdr_auth)
    ).json()["items"]
    assert [r["run_no"] for r in runs_after] == [2, 1]
    assert all(r["status"] == "done" for r in runs_after)

    # Batch rerun: author -> 403; reviewer -> 202 throttled (max_docs=2, finalized skipped)
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/campaigns/{cmp_id}/analyses/rerun",
            headers=hdr_auth,
        )
    ).status_code == 403
    batch = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns/{cmp_id}/analyses/rerun",
        headers=hdr_rev,
    )
    assert batch.status_code == 202, batch.text
    batch_json = batch.json()
    assert batch_json["queued_count"] == 2
    assert batch_json["skipped_count"] >= 2
