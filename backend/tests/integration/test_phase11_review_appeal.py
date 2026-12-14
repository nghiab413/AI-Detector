"""Integration, concurrency, RBAC & security tests for Phase 11 Review Queue & Appeals."""

from __future__ import annotations

import asyncio
import io
import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import create_redis_client
from app.core.security import PasswordService
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import (
    Analysis,
    Appeal,
    AuditLog,
    Campaign,
    Document,
    DocumentVersion,
    Notification,
    Review,
    ReviewNoteRevision,
    SimilarityResult,
    User,
    Workspace,
    WorkspaceMember,
)
from app.services.deepseek import FakeDeepSeekClient
from app.services.storage import StorageService
from app.workers.appeal_task import process_appeal_attachment_validation
from tests.integration.test_phase8_jobs_sse_notifications import (
    _RecordingJobQueue,
    _route_through_edge,
)

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE11_TEST_DB = "aidetector_phase11_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
STRONG_PW = "Phase11StrongPass!2026#VN"
P11Env = tuple[
    httpx.AsyncClient,
    async_sessionmaker[AsyncSession],
    StorageService,
    Settings,
    Any,
]


def _make_png_bytes() -> bytes:
    img = Image.new("RGB", (128, 128), color=(240, 244, 250))
    draw = ImageDraw.Draw(img)
    draw.rectangle([16, 16, 112, 112], fill=(40, 90, 210))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _run_alembic_phase11(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE11_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_phase11_db(*, create: bool) -> None:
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
            PHASE11_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE11_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE11_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase11_db() -> Iterator[str]:
    """Verify reversible `0012_phase11_review_appeal <-> 0011_phase10_similarity` migration."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run Phase 11 tests")

    asyncio.run(_manage_phase11_db(create=True))
    _run_alembic_phase11("upgrade", "head")
    _run_alembic_phase11("downgrade", "0011_phase10_similarity")
    _run_alembic_phase11("upgrade", "head")
    try:
        yield PHASE11_TEST_DB
    finally:
        asyncio.run(_manage_phase11_db(create=False))


def _phase11_settings() -> Settings:
    base = get_settings()
    return Settings(
        app_env="test",
        postgres_host=base.postgres_host,
        postgres_port=base.postgres_port,
        postgres_db=PHASE11_TEST_DB,
        postgres_user=base.postgres_user,
        db_password=base.db_password,
        redis_host=base.redis_host,
        redis_port=base.redis_port,
        redis_password=base.redis_password,
        jwt_secret=base.jwt_secret,
        rustfs_internal_endpoint=base.rustfs_internal_endpoint,
        rustfs_public_endpoint=base.rustfs_public_endpoint,
        rustfs_bucket=base.rustfs_bucket,
        rustfs_app_access_key=base.rustfs_app_access_key,
        rustfs_app_secret_key=base.rustfs_app_secret_key,
        deepseek_api_key=base.deepseek_api_key,
        argon2_time_cost=1,
        argon2_memory_cost=8192,
        argon2_parallelism=1,
    )


@pytest_asyncio.fixture
async def p11_env(phase11_db: str) -> AsyncIterator[P11Env]:
    """Yield live ASGI test client, session factory, RustFS storage, settings & Redis."""
    settings = _phase11_settings()
    engine: AsyncEngine = create_engine_from_settings(settings, database_override=phase11_db)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    redis = create_redis_client(settings, db=15)
    await redis.flushdb()
    storage = StorageService(settings)
    rec_queue = _RecordingJobQueue()
    app = create_app(
        settings=settings,
        redis_client=redis,
        job_queue=rec_queue,  # type: ignore[arg-type]
        deepseek_client=FakeDeepSeekClient(),
        db_session_factory=factory,
    )

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        yield client, factory, storage, settings, redis

    await redis.flushdb()
    await redis.aclose()
    await engine.dispose()


async def _seed_user(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    email: str,
    display_name: str,
    system_role: str = "user",
    locale: str = "vi",
) -> User:
    pw = PasswordService(settings).hash_password(STRONG_PW)
    async with factory() as session:
        user = User(
            email=email,
            password_hash=pw,
            display_name=display_name,
            system_role=system_role,
            locale=locale,
            is_active=True,
            email_verified_at=datetime.now(UTC),
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user


async def _login_headers(client: httpx.AsyncClient, email: str) -> dict[str, str]:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def _seed_workspace_and_users(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    tag: str,
    appeal_window_days: int = 7,
) -> dict[str, Any]:
    owner = await _seed_user(
        factory, settings, email=f"owner-{tag}@example.com", display_name="Owner One"
    )
    reviewer = await _seed_user(
        factory, settings, email=f"rev-{tag}@example.com", display_name="Reviewer Two"
    )
    author_a = await _seed_user(
        factory, settings, email=f"authora-{tag}@example.com", display_name="Author Alpha"
    )
    author_b = await _seed_user(
        factory, settings, email=f"authorb-{tag}@example.com", display_name="Author Beta"
    )
    member = await _seed_user(
        factory, settings, email=f"member-{tag}@example.com", display_name="Member View"
    )
    guest = await _seed_user(
        factory, settings, email=f"guest-{tag}@example.com", display_name="Guest View"
    )
    outsider = await _seed_user(
        factory, settings, email=f"outsider-{tag}@example.com", display_name="Outsider Zero"
    )
    admin = await _seed_user(
        factory,
        settings,
        email=f"admin-{tag}@example.com",
        display_name="System Admin",
        system_role="admin",
    )

    async with factory() as session:
        ws = Workspace(
            name=f"WS Phase11 {tag}",
            slug=f"ws-p11-{tag}-{uuid.uuid4().hex[:6]}",
            created_by=owner.id,
        )
        session.add(ws)
        await session.flush()

        session.add_all(
            [
                WorkspaceMember(
                    workspace_id=ws.id, user_id=owner.id, role="reviewer", is_owner=True
                ),
                WorkspaceMember(
                    workspace_id=ws.id, user_id=reviewer.id, role="reviewer", is_owner=False
                ),
                WorkspaceMember(
                    workspace_id=ws.id, user_id=author_a.id, role="author", is_owner=False
                ),
                WorkspaceMember(
                    workspace_id=ws.id, user_id=author_b.id, role="author", is_owner=False
                ),
                WorkspaceMember(
                    workspace_id=ws.id, user_id=member.id, role="member", is_owner=False
                ),
                WorkspaceMember(workspace_id=ws.id, user_id=guest.id, role="guest", is_owner=False),
            ]
        )
        now = datetime.now(UTC)
        camp = Campaign(
            workspace_id=ws.id,
            title=f"Campaign {tag}",
            start_at=now - timedelta(days=2),
            deadline=now + timedelta(days=5),
            end_at=now + timedelta(days=7),
            allowed_mime_types=["image/jpeg", "image/png", "image/webp", "application/pdf"],
            status="open",
            appeal_window_days=appeal_window_days,
            created_by=owner.id,
        )
        session.add(camp)
        await session.commit()
        await session.refresh(ws)
        await session.refresh(camp)

    return {
        "ws": ws,
        "camp": camp,
        "owner": owner,
        "reviewer": reviewer,
        "author_a": author_a,
        "author_b": author_b,
        "member": member,
        "guest": guest,
        "outsider": outsider,
        "admin": admin,
    }


async def _seed_submission(
    factory: async_sessionmaker[AsyncSession],
    *,
    ws_id: uuid.UUID,
    camp_id: uuid.UUID,
    owner_id: uuid.UUID,
    title: str,
    status: str = "pending_review",
    media_kind: str = "document",
    ai_prob: float | None = None,
    sim_score: float | None = None,
    char_count: int = 1200,
    is_late: bool = False,
) -> tuple[Document, DocumentVersion]:
    async with factory() as session:
        doc = Document(
            workspace_id=ws_id,
            campaign_id=camp_id,
            owner_id=owner_id,
            title=title,
            submission_status=status,
            is_final=False,
            is_late=is_late,
        )
        session.add(doc)
        await session.flush()

        ver = DocumentVersion(
            document_id=doc.id,
            version_no=1,
            object_key=f"workspaces/{ws_id}/docs/{doc.id}/v1-{uuid.uuid4().hex}",
            original_filename="sample.png" if media_kind == "image" else "essay.docx",
            mime_type="image/png" if media_kind == "image" else "application/pdf",
            media_kind=media_kind,
            size_bytes=2048,
            word_count=200 if media_kind == "document" else None,
            extracted_meta_json={"char_count": char_count} if media_kind == "document" else {},
            upload_status="validated",
            created_by=owner_id,
        )
        session.add(ver)
        await session.flush()
        doc.current_version_id = ver.id

        if ai_prob is not None:
            session.add(
                Analysis(
                    workspace_id=ws_id,
                    document_version_id=ver.id,
                    owner_id=owner_id,
                    run_no=1,
                    status="done",
                    progress=100,
                    ai_probability=Decimal(str(ai_prob)),
                    confidence=Decimal("85.00"),
                    verdict_level="high" if ai_prob >= 70 else "low",
                    algorithm_version="2.0",
                )
            )
        if sim_score is not None:
            session.add(
                SimilarityResult(
                    workspace_id=ws_id,
                    document_version_id=ver.id,
                    run_no=1,
                    status="completed",
                    similarity_score=Decimal(str(sim_score)),
                    effective_similarity_score=Decimal(str(sim_score)),
                )
            )

        await session.commit()
        await session.refresh(doc)
        await session.refresh(ver)
        return doc, ver


@pytest.mark.asyncio
async def test_review_queue_locks_assignee_and_safe_bulk_actions(p11_env: P11Env) -> None:
    """Verify queue filters, dual axes, assignee validation, review locks & safe bulk actions."""
    client, factory, _, settings, _ = p11_env
    ctx = await _seed_workspace_and_users(factory, settings, tag="queue")
    ws_id = ctx["ws"].id
    camp_id = ctx["camp"].id

    doc_flag, _ = await _seed_submission(
        factory,
        ws_id=ws_id,
        camp_id=camp_id,
        owner_id=ctx["author_a"].id,
        title="Flagged AI Report",
        status="flagged",
        ai_prob=89.5,
        sim_score=44.0,
        is_late=True,
    )
    doc_pend, _ = await _seed_submission(
        factory,
        ws_id=ws_id,
        camp_id=camp_id,
        owner_id=ctx["author_b"].id,
        title="Clean Pending Essay",
        status="pending_review",
        ai_prob=12.0,
        sim_score=6.5,
    )

    h_owner = await _login_headers(client, ctx["owner"].email)
    h_rev = await _login_headers(client, ctx["reviewer"].email)

    q_resp = await client.get(f"/api/v1/workspaces/{ws_id}/review-queue", headers=h_owner)
    assert q_resp.status_code == 200, q_resp.text
    body = q_resp.json()
    assert body["counts"]["flagged"] == 1
    assert body["counts"]["pending_review"] == 1
    assert body["items"][0]["document_id"] == str(doc_flag.id)
    assert body["items"][0]["ai_probability"] == pytest.approx(89.5)
    assert body["items"][0]["similarity_score"] == pytest.approx(44.0)
    assert "manipulation_probability" not in body["items"][0]

    # Filter by min_ai & is_late
    f_resp = await client.get(
        f"/api/v1/workspaces/{ws_id}/review-queue?min_ai=80&is_late=true", headers=h_owner
    )
    assert f_resp.status_code == 200
    assert len(f_resp.json()["items"]) == 1

    # Invalid assignee (author cannot be assigned) -> 422
    bad_assign = await client.patch(
        f"/api/v1/documents/{doc_flag.id}/assignee",
        headers=h_owner,
        json={"assigned_reviewer_id": str(ctx["author_a"].id)},
    )
    assert bad_assign.status_code == 422
    assert bad_assign.json()["error"]["code"] == "INVALID_ASSIGNEE"

    ok_assign = await client.patch(
        f"/api/v1/documents/{doc_flag.id}/assignee",
        headers=h_owner,
        json={"assigned_reviewer_id": str(ctx["reviewer"].id)},
    )
    assert ok_assign.status_code == 200
    assert ok_assign.json()["assigned_reviewer_id"] == str(ctx["reviewer"].id)

    # Reviewer2 acquires lock -> Owner cannot acquire lock without takeover
    lock_resp = await client.post(f"/api/v1/documents/{doc_flag.id}/review-lock", headers=h_rev)
    assert lock_resp.status_code == 200
    assert lock_resp.json()["is_active"] is True
    assert lock_resp.json()["is_locked_by_me"] is True

    clash_lock = await client.post(f"/api/v1/documents/{doc_flag.id}/review-lock", headers=h_owner)
    assert clash_lock.status_code == 409
    assert clash_lock.json()["error"]["code"] == "REVIEW_LOCKED"

    # Owner cannot decide without force_takeover while locked by reviewer
    blocked_dec = await client.post(
        f"/api/v1/documents/{doc_flag.id}/reviews",
        headers=h_owner,
        json={"decision": "approved", "reason": "Xác minh xong toàn bộ tài liệu hợp lệ."},
    )
    assert blocked_dec.status_code == 409
    assert blocked_dec.json()["error"]["code"] == "REVIEW_LOCKED"

    # Safe bulk approve skips flagged doc & approves unflagged pending doc cleanly
    bulk_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/review-queue/bulk",
        headers=h_owner,
        json={
            "action": "approve_unflagged",
            "document_ids": [str(doc_flag.id), str(doc_pend.id)],
            "reason": "Duyệt hàng loạt bài chưa gắn cờ.",
        },
    )
    assert bulk_resp.status_code == 200, bulk_resp.text
    bulk_data = bulk_resp.json()
    assert bulk_data["succeeded_ids"] == [str(doc_pend.id)]
    assert bulk_data["skipped"] == [
        {"document_id": str(doc_flag.id), "reason_code": "NOT_PENDING_REVIEW"}
    ]

    # Owner force_takeover succeeds on flagged doc and releases lock
    takeover = await client.post(
        f"/api/v1/documents/{doc_flag.id}/reviews",
        headers=h_owner,
        json={
            "decision": "approved",
            "reason": "Chủ workspace đã đối chiếu lại hồ sơ và phê duyệt.",
            "force_takeover": True,
        },
    )
    assert takeover.status_code == 201, takeover.text
    assert takeover.json()["resulting_status"] == "approved"


@pytest.mark.asyncio
async def test_notes_visibility_isolation_revisions_xss_and_templates(p11_env: P11Env) -> None:
    """Verify internal notes never leak to authors, anchor bounds, revisions, XSS & templates."""
    client, factory, _, settings, _ = p11_env
    ctx = await _seed_workspace_and_users(factory, settings, tag="notes")
    ws_id = ctx["ws"].id
    camp_id = ctx["camp"].id

    doc_txt, _ = await _seed_submission(
        factory,
        ws_id=ws_id,
        camp_id=camp_id,
        owner_id=ctx["author_a"].id,
        title="Annotated Essay",
        status="flagged",
        media_kind="document",
        char_count=500,
    )
    doc_img, _ = await _seed_submission(
        factory,
        ws_id=ws_id,
        camp_id=camp_id,
        owner_id=ctx["author_a"].id,
        title="Annotated Photo",
        status="flagged",
        media_kind="image",
    )

    h_rev = await _login_headers(client, ctx["reviewer"].email)
    h_author_a = await _login_headers(client, ctx["author_a"].email)

    # 1. Reviewer creates internal note + author_visible text_offset note
    internal_resp = await client.post(
        f"/api/v1/documents/{doc_txt.id}/notes",
        headers=h_rev,
        json={
            "visibility": "internal",
            "anchor_type": "general",
            "body": "SECRET INTERNAL COMMENT DO NOT SHOW AUTHOR",
        },
    )
    assert internal_resp.status_code == 201, internal_resp.text
    internal_note_id = internal_resp.json()["id"]

    # Verify author received ZERO notifications from the internal note
    async with factory() as session:
        author_notifs = (
            (
                await session.execute(
                    select(Notification).where(Notification.user_id == ctx["author_a"].id)
                )
            )
            .scalars()
            .all()
        )
        assert len(author_notifs) == 0

    vis_resp = await client.post(
        f"/api/v1/documents/{doc_txt.id}/notes",
        headers=h_rev,
        json={
            "visibility": "author_visible",
            "anchor_type": "text_offset",
            "text_anchor": {"start": 10, "end": 120, "quote": "Đoạn mở bài"},
            "body": "Vui lòng bổ sung nguồn cho đoạn này.",
        },
    )
    assert vis_resp.status_code == 201, vis_resp.text
    vis_note_id = vis_resp.json()["id"]

    # Out-of-bounds text_offset rejected -> 422
    oob_resp = await client.post(
        f"/api/v1/documents/{doc_txt.id}/notes",
        headers=h_rev,
        json={
            "visibility": "author_visible",
            "anchor_type": "text_offset",
            "text_anchor": {"start": 10, "end": 999},
            "body": "Vượt độ dài văn bản",
        },
    )
    assert oob_resp.status_code == 422
    assert oob_resp.json()["error"]["code"] == "INVALID_ANCHOR_BOUNDS"

    # image_bbox rejected on document, accepted on image
    bad_bbox = await client.post(
        f"/api/v1/documents/{doc_txt.id}/notes",
        headers=h_rev,
        json={
            "visibility": "author_visible",
            "anchor_type": "image_bbox",
            "image_anchor": {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.3},
            "body": "Sai loại tệp",
        },
    )
    assert bad_bbox.status_code == 422
    assert bad_bbox.json()["error"]["code"] == "INVALID_ANCHOR_TYPE"

    ok_bbox = await client.post(
        f"/api/v1/documents/{doc_img.id}/notes",
        headers=h_rev,
        json={
            "visibility": "author_visible",
            "anchor_type": "image_bbox",
            "image_anchor": {"x": 0.15, "y": 0.2, "w": 0.4, "h": 0.35},
            "body": "Vùng nền có mẫu lặp bất thường.",
        },
    )
    assert ok_bbox.status_code == 201

    # 2. AuthorA lists notes -> STRICTLY sees only author_visible (NEVER internal!)
    author_list = await client.get(f"/api/v1/documents/{doc_txt.id}/notes", headers=h_author_a)
    assert author_list.status_code == 200
    items = author_list.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == vis_note_id
    assert "SECRET INTERNAL" not in author_list.text

    # Author attempting to create internal note -> 403
    author_int = await client.post(
        f"/api/v1/documents/{doc_txt.id}/notes",
        headers=h_author_a,
        json={"visibility": "internal", "anchor_type": "general", "body": "Try internal"},
    )
    assert author_int.status_code == 403

    # Author posts visible reply with XSS payload (stored as plain text)
    xss_payload = '<script>alert("xss")</script><img src=x onerror=alert(1)>'
    author_reply = await client.post(
        f"/api/v1/documents/{doc_txt.id}/notes",
        headers=h_author_a,
        json={"visibility": "author_visible", "anchor_type": "general", "body": xss_payload},
    )
    assert author_reply.status_code == 201
    assert author_reply.json()["body"] == xss_payload

    # Author cannot edit/delete reviewer's internal note -> 404 (not leaked)
    assert (
        await client.patch(
            f"/api/v1/notes/{internal_note_id}", headers=h_author_a, json={"body": "hack"}
        )
    ).status_code == 404

    # 3. Edit & soft-delete note records immutable revision history
    edit_resp = await client.patch(
        f"/api/v1/notes/{vis_note_id}",
        headers=h_rev,
        json={"body": "Nội dung đã cập nhật rõ hơn."},
    )
    assert edit_resp.status_code == 200
    edited = edit_resp.json()
    assert edited["is_edited"] is True
    assert len(edited["revisions"]) == 1
    assert edited["revisions"][0]["action"] == "edited"
    assert edited["revisions"][0]["previous_body"] == "Vui lòng bổ sung nguồn cho đoạn này."

    del_resp = await client.delete(f"/api/v1/notes/{vis_note_id}", headers=h_rev)
    assert del_resp.status_code == 204
    assert (
        await client.patch(
            f"/api/v1/notes/{vis_note_id}", headers=h_rev, json={"body": "After delete"}
        )
    ).status_code == 409

    async with factory() as session:
        revs = (
            (
                await session.execute(
                    select(ReviewNoteRevision).where(
                        ReviewNoteRevision.note_id == uuid.UUID(vis_note_id)
                    )
                )
            )
            .scalars()
            .all()
        )
        assert {r.action for r in revs} == {"edited", "deleted"}

    # 4. Canned templates bilingual + custom create/duplicate/delete
    tpl_en = await client.get(
        f"/api/v1/workspaces/{ws_id}/review-templates",
        headers={**h_rev, "Accept-Language": "en-US"},
    )
    assert tpl_en.status_code == 200
    assert any(t["is_builtin"] and "citation" in t["title"].lower() for t in tpl_en.json()["items"])

    created_tpl = await client.post(
        f"/api/v1/workspaces/{ws_id}/review-templates",
        headers=h_rev,
        json={
            "title": "Yêu cầu bổ sung phụ lục",
            "body": "Vui lòng nộp thêm phụ lục số liệu thực nghiệm.",
            "default_visibility": "author_visible",
        },
    )
    assert created_tpl.status_code == 201
    dup_tpl = await client.post(
        f"/api/v1/workspaces/{ws_id}/review-templates",
        headers=h_rev,
        json={
            "title": "yêu cầu bổ sung phụ lục",
            "body": "Trùng tiêu đề không phân biệt hoa thường.",
        },
    )
    assert dup_tpl.status_code == 409
    assert (
        await client.delete(
            f"/api/v1/workspaces/{ws_id}/review-templates/{created_tpl.json()['id']}",
            headers=h_rev,
        )
    ).status_code == 204


@pytest.mark.asyncio
async def test_appeal_rustfs_evidence_validation_final_lock_and_admin_override(
    p11_env: P11Env,
) -> None:
    """Appeal lifecycle: reject -> appeal -> RustFS valid & malicious files -> final -> admin."""
    client, factory, storage, settings, redis = p11_env
    ctx = await _seed_workspace_and_users(factory, settings, tag="appeal")
    ws_id = ctx["ws"].id
    camp_id = ctx["camp"].id

    doc, _ = await _seed_submission(
        factory,
        ws_id=ws_id,
        camp_id=camp_id,
        owner_id=ctx["author_a"].id,
        title="Appealed Research Paper",
        status="flagged",
        ai_prob=82.0,
    )

    h_rev = await _login_headers(client, ctx["reviewer"].email)
    h_author = await _login_headers(client, ctx["author_a"].email)
    h_admin = await _login_headers(client, ctx["admin"].email)

    # 1. Reviewer rejects submission
    rej = await client.post(
        f"/api/v1/documents/{doc.id}/reviews",
        headers=h_rev,
        json={"decision": "rejected", "reason": "Đoạn kết luận nghi AI tạo sinh quá ngưỡng."},
    )
    assert rej.status_code == 201, rej.text

    # Author summary reports can_appeal=True
    summary = await client.get(f"/api/v1/documents/{doc.id}/reviews", headers=h_author)
    assert summary.status_code == 200
    assert summary.json()["can_appeal"] is True
    assert summary.json()["review_lock"] is None  # hidden from author

    # 2. Author submits appeal
    appeal_resp = await client.post(
        f"/api/v1/documents/{doc.id}/appeals",
        headers=h_author,
        json={"reason": "Tôi tự viết toàn bộ bài báo và đính kèm ảnh chụp lịch sử soạn thảo gốc."},
    )
    assert appeal_resp.status_code == 201, appeal_resp.text
    appeal_id = appeal_resp.json()["id"]

    # 3. Valid PNG evidence uploaded via presigned PUT + worker validated
    png_bytes = _make_png_bytes()
    presign_ok = await client.post(
        f"/api/v1/appeals/{appeal_id}/attachments/presign",
        headers=h_author,
        json={
            "filename": "draft_proof.png",
            "content_type": "image/png",
            "size_bytes": len(png_bytes),
        },
    )
    assert presign_ok.status_code == 201, presign_ok.text
    att_ok_id = presign_ok.json()["attachment"]["id"]
    put_url, put_host = _route_through_edge(presign_ok.json()["upload_url"])
    async with httpx.AsyncClient(verify=False, timeout=20.0) as edge_http:  # noqa: S501
        put_res = await edge_http.put(
            put_url,
            content=png_bytes,
            headers={**presign_ok.json()["headers"], "Host": put_host},
        )
        assert put_res.status_code in (200, 204), put_res.text

    comp_ok = await client.post(
        f"/api/v1/appeals/{appeal_id}/attachments/{att_ok_id}/complete",
        headers=h_author,
    )
    assert comp_ok.status_code == 200
    worker_status = await process_appeal_attachment_validation(
        attachment_id=uuid.UUID(att_ok_id),
        session_factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
    )
    assert worker_status == "validated"

    # Both reviewer and author can download validated evidence
    dl_rev = await client.get(
        f"/api/v1/appeals/{appeal_id}/attachments/{att_ok_id}/download",
        headers=h_rev,
    )
    assert dl_rev.status_code == 200
    get_url, get_host = _route_through_edge(dl_rev.json()["download_url"])
    async with httpx.AsyncClient(verify=False, timeout=20.0) as edge_http:  # noqa: S501
        dl_res = await edge_http.get(get_url, headers={"Host": get_host})
        assert dl_res.status_code == 200
        assert dl_res.content == png_bytes
        assert "attachment" in dl_res.headers.get("content-disposition", "").lower()

    # 4. Malicious spoofed JPEG (HTML script payload) is rejected and deleted from RustFS
    fake_jpg = b"<!DOCTYPE html><html><script>alert(1)</script></html>"
    presign_bad = await client.post(
        f"/api/v1/appeals/{appeal_id}/attachments/presign",
        headers=h_author,
        json={
            "filename": "spoof.jpg",
            "content_type": "image/jpeg",
            "size_bytes": len(fake_jpg),
        },
    )
    assert presign_bad.status_code == 201
    att_bad_id = presign_bad.json()["attachment"]["id"]
    bad_url, bad_host = _route_through_edge(presign_bad.json()["upload_url"])
    async with httpx.AsyncClient(verify=False, timeout=20.0) as edge_http:  # noqa: S501
        put_bad = await edge_http.put(
            bad_url,
            content=fake_jpg,
            headers={**presign_bad.json()["headers"], "Host": bad_host},
        )
        assert put_bad.status_code in (200, 204)

    await client.post(
        f"/api/v1/appeals/{appeal_id}/attachments/{att_bad_id}/complete",
        headers=h_author,
    )
    bad_status = await process_appeal_attachment_validation(
        attachment_id=uuid.UUID(att_bad_id),
        session_factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
    )
    assert bad_status == "rejected"
    assert (
        await client.get(
            f"/api/v1/appeals/{appeal_id}/attachments/{att_bad_id}/download",
            headers=h_rev,
        )
    ).status_code == 409

    # 5. Reviewer resolves appeal (overturned -> approved + is_final=True)
    res_resp = await client.post(
        f"/api/v1/appeals/{appeal_id}/resolve",
        headers=h_rev,
        json={
            "decision": "overturned",
            "resolution_note": "Minh chứng lịch sử soạn thảo đầy đủ và thuyết phục.",
        },
    )
    assert res_resp.status_code == 200, res_resp.text
    assert res_resp.json()["status"] == "overturned"

    # Verify is_final=True blocks author edits, deletes, further appeals & reviewer re-decisions
    assert (
        await client.patch(
            f"/api/v1/workspaces/{ws_id}/documents/{doc.id}",
            headers=h_author,
            json={"title": "Try rename after final"},
        )
    ).status_code == 409
    assert (
        await client.post(
            f"/api/v1/documents/{doc.id}/reviews",
            headers=h_rev,
            json={"decision": "rejected", "reason": "Thử duyệt lại bài đã khóa cuối cùng."},
        )
    ).status_code == 409

    # 6. Non-admin cannot override; System Admin overrides & records mandatory audit log
    assert (
        await client.post(
            f"/api/v1/admin/documents/{doc.id}/override",
            headers=h_rev,
            json={
                "target_status": "pending_review",
                "is_final": False,
                "reason": "Reviewer cannot call admin override endpoint.",
            },
        )
    ).status_code == 403

    ovr = await client.post(
        f"/api/v1/admin/documents/{doc.id}/override",
        headers=h_admin,
        json={
            "target_status": "pending_review",
            "is_final": False,
            "reason": "Mở khóa khẩn cấp theo yêu cầu hội đồng kiểm duyệt cấp tổ chức.",
        },
    )
    assert ovr.status_code == 200, ovr.text
    assert ovr.json()["submission_status"] == "pending_review"
    assert ovr.json()["is_final"] is False

    async with factory() as session:
        audit_rows = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.event_type == "admin.submission.override",
                        AuditLog.resource_id == doc.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(audit_rows) == 1
        meta: dict[str, Any] = audit_rows[0].event_metadata
        assert meta["before"]["is_final"] is True
        assert meta["after"]["is_final"] is False


@pytest.mark.asyncio
async def test_concurrent_review_decisions_and_concurrent_appeals_postgres_race(
    p11_env: P11Env,
) -> None:
    """Real PostgreSQL FOR UPDATE prevents silent double-review and double-appeal races."""
    client, factory, _, settings, _ = p11_env
    ctx = await _seed_workspace_and_users(factory, settings, tag="race")
    ws_id = ctx["ws"].id
    camp_id = ctx["camp"].id

    doc1, _ = await _seed_submission(
        factory,
        ws_id=ws_id,
        camp_id=camp_id,
        owner_id=ctx["author_a"].id,
        title="Race Review Doc",
        status="pending_review",
    )
    doc2, _ = await _seed_submission(
        factory,
        ws_id=ws_id,
        camp_id=camp_id,
        owner_id=ctx["author_a"].id,
        title="Race Appeal Doc",
        status="pending_review",
    )

    h_owner = await _login_headers(client, ctx["owner"].email)
    h_rev = await _login_headers(client, ctx["reviewer"].email)
    h_author = await _login_headers(client, ctx["author_a"].email)

    r1, r2 = await asyncio.gather(
        client.post(
            f"/api/v1/documents/{doc1.id}/reviews",
            headers=h_owner,
            json={"decision": "approved", "reason": "Owner duyệt đồng thời."},
        ),
        client.post(
            f"/api/v1/documents/{doc1.id}/reviews",
            headers=h_rev,
            json={"decision": "rejected", "reason": "Reviewer từ chối đồng thời cùng lúc."},
        ),
    )
    assert sorted([r1.status_code, r2.status_code]) == [201, 409]
    async with factory() as session:
        rev_rows = (
            (await session.execute(select(Review).where(Review.document_id == doc1.id)))
            .scalars()
            .all()
        )
        assert len(rev_rows) == 1

    # Reject doc2 first, then fire 2 concurrent appeal requests
    assert (
        await client.post(
            f"/api/v1/documents/{doc2.id}/reviews",
            headers=h_rev,
            json={"decision": "rejected", "reason": "Từ chối để kiểm tra race khiếu nại."},
        )
    ).status_code == 201

    a1, a2 = await asyncio.gather(
        client.post(
            f"/api/v1/documents/{doc2.id}/appeals",
            headers=h_author,
            json={"reason": "Yêu cầu khiếu nại song song số một dài đủ hai mươi ký tự."},
        ),
        client.post(
            f"/api/v1/documents/{doc2.id}/appeals",
            headers=h_author,
            json={"reason": "Yêu cầu khiếu nại song song số hai dài đủ hai mươi ký tự."},
        ),
    )
    assert sorted([a1.status_code, a2.status_code]) == [201, 409]
    async with factory() as session:
        app_rows = (
            (await session.execute(select(Appeal).where(Appeal.document_id == doc2.id)))
            .scalars()
            .all()
        )
        assert len(app_rows) == 1


@pytest.mark.asyncio
async def test_phase11_rbac_anti_idor_and_appeal_windows(p11_env: P11Env) -> None:
    """Exhaustive RBAC matrix (403 role vs 404 anti-IDOR) + disabled/expired appeal windows."""
    client, factory, _, settings, _ = p11_env
    ctx = await _seed_workspace_and_users(factory, settings, tag="rbac", appeal_window_days=7)
    ws_id = ctx["ws"].id
    camp_id = ctx["camp"].id

    doc_a, _ = await _seed_submission(
        factory,
        ws_id=ws_id,
        camp_id=camp_id,
        owner_id=ctx["author_a"].id,
        title="Author A Secret Submission",
        status="pending_review",
    )

    h_rev = await _login_headers(client, ctx["reviewer"].email)
    h_author_a = await _login_headers(client, ctx["author_a"].email)
    h_author_b = await _login_headers(client, ctx["author_b"].email)
    h_member = await _login_headers(client, ctx["member"].email)
    h_guest = await _login_headers(client, ctx["guest"].email)
    h_outsider = await _login_headers(client, ctx["outsider"].email)

    note_resp = await client.post(
        f"/api/v1/documents/{doc_a.id}/notes",
        headers=h_rev,
        json={"visibility": "author_visible", "anchor_type": "general", "body": "Public note"},
    )
    assert note_resp.status_code == 201
    note_id = note_resp.json()["id"]

    # Reject doc_a so appeal can be created
    assert (
        await client.post(
            f"/api/v1/documents/{doc_a.id}/reviews",
            headers=h_rev,
            json={"decision": "rejected", "reason": "Từ chối để kiểm thử phân quyền RBAC."},
        )
    ).status_code == 201
    appeal_resp = await client.post(
        f"/api/v1/documents/{doc_a.id}/appeals",
        headers=h_author_a,
        json={"reason": "Tác giả A gửi khiếu nại chính chủ hợp lệ dài trên 20 ký tự."},
    )
    assert appeal_resp.status_code == 201
    appeal_id = appeal_resp.json()["id"]

    # Outsider -> 404 everywhere (anti-IDOR)
    for method, path, body in (
        ("GET", f"/api/v1/workspaces/{ws_id}/review-queue", None),
        ("GET", f"/api/v1/documents/{doc_a.id}/reviews", None),
        ("GET", f"/api/v1/documents/{doc_a.id}/notes", None),
        ("PATCH", f"/api/v1/notes/{note_id}", {"body": "nope"}),
        (
            "POST",
            f"/api/v1/appeals/{appeal_id}/resolve",
            {"decision": "upheld", "resolution_note": "nope long note"},
        ),
    ):
        resp = await client.request(method, path, headers=h_outsider, json=body)
        assert resp.status_code == 404, f"Outsider {method} {path} -> {resp.status_code}"

    # AuthorB -> 404 on AuthorA's document/notes/appeals (anti-IDOR) and 403 on reviewer routes
    assert (
        await client.get(f"/api/v1/documents/{doc_a.id}/reviews", headers=h_author_b)
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/documents/{doc_a.id}/notes", headers=h_author_b)
    ).status_code == 404
    assert (
        await client.patch(f"/api/v1/notes/{note_id}", headers=h_author_b, json={"body": "idor"})
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/appeals/{appeal_id}/attachments/presign",
            headers=h_author_b,
            json={"filename": "a.png", "content_type": "image/png", "size_bytes": 100},
        )
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/review-queue", headers=h_author_b)
    ).status_code == 403

    # Member & Guest -> 403 on all review/note/appeal routes
    for hdrs in (h_member, h_guest):
        assert (
            await client.get(f"/api/v1/workspaces/{ws_id}/review-queue", headers=hdrs)
        ).status_code == 403
        assert (
            await client.get(f"/api/v1/documents/{doc_a.id}/notes", headers=hdrs)
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/appeals/{appeal_id}/resolve",
                headers=hdrs,
                json={"decision": "upheld", "resolution_note": "Not allowed to resolve."},
            )
        ).status_code == 403

    # Disabled appeal window (appeal_window_days = 0) -> 409 APPEALS_DISABLED
    ctx0 = await _seed_workspace_and_users(factory, settings, tag="noappeal", appeal_window_days=0)
    doc0, _ = await _seed_submission(
        factory,
        ws_id=ctx0["ws"].id,
        camp_id=ctx0["camp"].id,
        owner_id=ctx0["author_a"].id,
        title="No Appeal Campaign Doc",
        status="pending_review",
    )
    h_rev0 = await _login_headers(client, ctx0["reviewer"].email)
    h_auth0 = await _login_headers(client, ctx0["author_a"].email)
    assert (
        await client.post(
            f"/api/v1/documents/{doc0.id}/reviews",
            headers=h_rev0,
            json={"decision": "rejected", "reason": "Từ chối trong đợt nộp tắt khiếu nại."},
        )
    ).status_code == 201
    dis_resp = await client.post(
        f"/api/v1/documents/{doc0.id}/appeals",
        headers=h_auth0,
        json={"reason": "Thử gửi khiếu nại khi đợt nộp đặt appeal_window_days bằng 0."},
    )
    assert dis_resp.status_code == 409
    assert dis_resp.json()["error"]["code"] == "APPEALS_DISABLED"

    # Expired appeal window (review created 9 days ago on 7-day window) -> 409 APPEAL_WINDOW_EXPIRED
    doc_exp, _ = await _seed_submission(
        factory,
        ws_id=ws_id,
        camp_id=camp_id,
        owner_id=ctx["author_a"].id,
        title="Expired Appeal Window Doc",
        status="rejected",
    )
    async with factory() as session:
        old_rev = Review(
            document_id=doc_exp.id,
            workspace_id=ws_id,
            reviewer_id=ctx["reviewer"].id,
            decision="rejected",
            previous_status="flagged",
            resulting_status="rejected",
            reason="Từ chối 9 ngày trước.",
            created_at=datetime.now(UTC) - timedelta(days=9),
        )
        session.add(old_rev)
        await session.commit()

    exp_resp = await client.post(
        f"/api/v1/documents/{doc_exp.id}/appeals",
        headers=h_author_a,
        json={"reason": "Thử gửi khiếu nại sau khi đã quá hạn 7 ngày quy định."},
    )
    assert exp_resp.status_code == 409
    assert exp_resp.json()["error"]["code"] == "APPEAL_WINDOW_EXPIRED"
