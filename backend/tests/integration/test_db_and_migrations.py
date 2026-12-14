"""Integration tests against real PostgreSQL for Alembic migrations, constraints, and AuditService.

Never mocks the database — executes real Alembic upgrade/downgrade and SQL constraints
inside an isolated PostgreSQL database (`aidetector_test`).
"""

import asyncio
import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.logging import REDACTED
from app.db.session import create_engine_from_settings
from app.models import (
    Analysis,
    AnalysisSignal,
    AuditLog,
    ChatMessage,
    ChatSession,
    FileRecord,
    RefreshToken,
    User,
)
from app.schemas.audit import AuditEventCreate
from app.services.audit import AuditService

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
TEST_DB_NAME = "aidetector_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _run_alembic(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = TEST_DB_NAME
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _recreate_test_database(*, create: bool) -> None:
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
            TEST_DB_NAME,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def migrated_test_db() -> Iterator[str]:
    """Create isolated PostgreSQL DB and verify full Alembic upgrade/downgrade/upgrade cycle."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker/test stack to run PostgreSQL tests")

    asyncio.run(_recreate_test_database(create=True))
    _run_alembic("upgrade", "head")
    _run_alembic("downgrade", "base")
    _run_alembic("upgrade", "head")

    try:
        yield TEST_DB_NAME
    finally:
        asyncio.run(_recreate_test_database(create=False))


@pytest_asyncio.fixture
async def migrated_test_engine(migrated_test_db: str) -> AsyncIterator[AsyncEngine]:
    """Yield a function-scoped AsyncEngine bound to the migrated PostgreSQL test DB."""
    engine = create_engine_from_settings(get_settings(), database_override=migrated_test_db)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def db_session(migrated_test_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Yield an async session connected to the migrated PostgreSQL test DB."""
    factory = async_sessionmaker(migrated_test_engine, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest.mark.asyncio
async def test_all_expected_tables_created_by_alembic(migrated_test_engine: AsyncEngine) -> None:
    """All 8 tables defined in 03-data-model.md exist after alembic upgrade head."""
    async with migrated_test_engine.connect() as conn:
        table_names = await conn.run_sync(
            lambda sync_conn: set(inspect(sync_conn).get_table_names())
        )

    expected = {
        "users",
        "refresh_tokens",
        "files",
        "analyses",
        "analysis_signals",
        "chat_sessions",
        "chat_messages",
        "audit_logs",
    }
    assert expected.issubset(table_names)


@pytest.mark.asyncio
async def test_case_insensitive_unique_email_and_check_constraints(
    db_session: AsyncSession,
) -> None:
    """PostgreSQL enforces LOWER(email) uniqueness, NOT NULL, FK, and CHECK constraints."""
    user1 = User(email="CaseTest@Example.com", password_hash="$argon2id$hash1")
    db_session.add(user1)
    await db_session.commit()

    # Duplicate email differing only in case -> IntegrityError
    user2 = User(email="casetest@example.com", password_hash="$argon2id$hash2")
    db_session.add(user2)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # Invalid role violates CHECK constraint
    bad_role = User(email="badrole@example.com", password_hash="$argon2id$h", role="superadmin")
    db_session.add(bad_role)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # Foreign key violation on non-existent owner_id
    orphan_file = FileRecord(
        owner_id=uuid.uuid4(),
        object_key=f"users/{uuid.uuid4()}/{uuid.uuid4()}",
        original_filename="test.jpg",
        declared_mime="image/jpeg",
        file_category="image",
        declared_size=1024,
        expires_at=datetime.now(UTC) + timedelta(days=30),
    )
    db_session.add(orphan_file)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_cascade_deletes_and_audit_service_sanitization(db_session: AsyncSession) -> None:
    """Deleting a user cascades owned records while preserving anonymized audit logs."""
    user = User(email="cascade@example.com", password_hash="$argon2id$hash")
    db_session.add(user)
    await db_session.flush()

    now = datetime.now(UTC)
    token = RefreshToken(
        user_id=user.id,
        token_hash="a" * 64,
        family_id=uuid.uuid4(),
        expires_at=now + timedelta(days=14),
    )
    file_rec = FileRecord(
        owner_id=user.id,
        object_key=f"users/{user.id}/{uuid.uuid4()}",
        original_filename="sample.pdf",
        declared_mime="application/pdf",
        file_category="pdf",
        declared_size=2048,
        status="ready",
        expires_at=now + timedelta(days=30),
    )
    db_session.add_all([token, file_rec])
    await db_session.flush()

    analysis = Analysis(
        owner_id=user.id,
        file_id=file_rec.id,
        algorithm_version="2.0",
        status="done",
        progress=100,
        ai_probability=Decimal("42.50"),
        confidence=Decimal("75.00"),
        verdict_level="medium",
    )
    db_session.add(analysis)
    await db_session.flush()

    # Partial unique index rejects duplicate active analysis for (file_id, algorithm_version)
    dup_analysis = Analysis(
        owner_id=user.id,
        file_id=file_rec.id,
        algorithm_version="2.0",
        status="queued",
    )
    db_session.add(dup_analysis)
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()

    # Re-create cleanly and attach signal, chat, and audit event
    user = User(email="cascade2@example.com", password_hash="$argon2id$hash")
    db_session.add(user)
    await db_session.flush()
    file_rec = FileRecord(
        owner_id=user.id,
        object_key=f"users/{user.id}/{uuid.uuid4()}",
        original_filename="sample2.pdf",
        declared_mime="application/pdf",
        file_category="pdf",
        declared_size=2048,
        status="ready",
        expires_at=now + timedelta(days=30),
    )
    db_session.add(file_rec)
    await db_session.flush()
    analysis = Analysis(
        owner_id=user.id,
        file_id=file_rec.id,
        algorithm_version="v1.0.0",
        status="done",
        progress=100,
    )
    db_session.add(analysis)
    await db_session.flush()
    signal = AnalysisSignal(
        owner_id=user.id,
        analysis_id=analysis.id,
        signal_name="txt_burstiness",
        target_axis="ai",
        value=Decimal("0.6500"),
        weight=Decimal("0.1800"),
        effective_weight=Decimal("0.2000"),
        status="ok",
        evidence="Độ dài câu khá đều.",
    )
    chat_session = ChatSession(owner_id=user.id, analysis_id=analysis.id)
    db_session.add_all([signal, chat_session])
    await db_session.flush()
    chat_msg = ChatMessage(
        owner_id=user.id,
        session_id=chat_session.id,
        role="user",
        content="Vì sao điểm trung bình?",
    )
    db_session.add(chat_msg)

    audit_service = AuditService(ip_hash_salt="test_audit_salt_value")
    audit_entry = await audit_service.record(
        db_session,
        AuditEventCreate(
            actor_user_id=user.id,
            event_type="auth.login.success",
            resource_type="user",
            resource_id=user.id,
            outcome="success",
            request_id="req_audit_001",
            ip_address="203.0.113.42",
            metadata={"password": "never_store_password", "reason": "ok"},
        ),
    )
    await db_session.commit()

    assert audit_entry.ip_hash is not None
    assert "203.0.113.42" not in audit_entry.ip_hash
    assert audit_entry.event_metadata["password"] == REDACTED
    assert audit_entry.event_metadata["reason"] == "ok"

    file_id = file_rec.id
    analysis_id = analysis.id
    chat_session_id = chat_session.id
    audit_id = audit_entry.id

    # Deleting user cascades files/analyses/signals/chat, sets audit_logs.actor_user_id = NULL
    await db_session.delete(user)
    await db_session.commit()

    assert (
        await db_session.execute(select(FileRecord).where(FileRecord.id == file_id))
    ).scalar_one_or_none() is None
    assert (
        await db_session.execute(select(Analysis).where(Analysis.id == analysis_id))
    ).scalar_one_or_none() is None
    assert (
        await db_session.execute(select(ChatSession).where(ChatSession.id == chat_session_id))
    ).scalar_one_or_none() is None

    db_session.expire_all()
    persisted_audit = (
        await db_session.execute(select(AuditLog).where(AuditLog.id == audit_id))
    ).scalar_one()
    assert persisted_audit.actor_user_id is None


@pytest.mark.asyncio
async def test_migration_0002_upgrade_downgrade_with_existing_v1_data(
    migrated_test_db: str,
) -> None:
    """Verify migration 0002 cleanly migrates pre-existing v1 analyses & signals up and down."""
    settings = get_settings()
    _run_alembic("downgrade", "0001_initial_schema")

    conn = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.db_password.get_secret_value(),
        database=migrated_test_db,
    )
    uid = uuid.uuid4()
    fid = uuid.uuid4()
    aid = uuid.uuid4()
    try:
        await conn.execute(
            "INSERT INTO users (id, email, password_hash) VALUES ($1, $2, $3)",
            uid,
            f"v1mig_{uid.hex[:8]}@example.com",
            "$argon2id$hash",
        )
        await conn.execute(
            """
            INSERT INTO files (
                id, owner_id, object_key, original_filename, declared_mime,
                file_category, declared_size, status, expires_at
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, NOW() + INTERVAL '30 days')
            """,
            fid,
            uid,
            f"users/{uid}/{fid}",
            "legacy.jpg",
            "image/jpeg",
            "image",
            4096,
            "ready",
        )
        await conn.execute(
            """
            INSERT INTO analyses (
                id, owner_id, file_id, algorithm_version, status, progress,
                ai_probability, manipulation_probability, confidence, verdict_level
            ) VALUES ($1, $2, $3, 'v1.0.0', 'done', 100, 40.00, 72.50, 68.00, 'high')
            """,
            aid,
            uid,
            fid,
        )
        await conn.execute(
            """
            INSERT INTO analysis_signals (
                id, owner_id, analysis_id, signal_name, target_axis, value, weight, status, evidence
            ) VALUES
                ($1, $4, $5, 'img_copy_move', 'manipulation', 0.85, 0.25, 'ok', 'legacy manip'),
                ($2, $4, $5, 'img_c2pa', 'both', 0.15, 0.20, 'ok', 'legacy c2pa'),
                ($3, $4, $5, 'img_ai_metadata_sig', 'ai', 0.00, 0.30, 'ok', 'legacy ai')
            """,
            uuid.uuid4(),
            uuid.uuid4(),
            uuid.uuid4(),
            uid,
            aid,
        )
    finally:
        await conn.close()

    # Upgrade to 0002 with live v1 rows present
    _run_alembic("upgrade", "0002_remove_manipulation_axis")

    conn = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.db_password.get_secret_value(),
        database=migrated_test_db,
    )
    try:
        cols = await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'analyses'"
        )
        col_names = {r["column_name"] for r in cols}
        assert "manipulation_probability" not in col_names

        sigs = await conn.fetch(
            "SELECT signal_name, target_axis FROM analysis_signals WHERE analysis_id = $1",
            aid,
        )
        sig_map = {r["signal_name"]: r["target_axis"] for r in sigs}
        assert "img_copy_move" not in sig_map
        assert sig_map == {"img_c2pa": "ai", "img_ai_metadata_sig": "ai"}

        # CHECK constraint rejects non-'ai' target_axis after migration 0002
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                """
                INSERT INTO analysis_signals (
                    id, owner_id, analysis_id, signal_name, target_axis,
                    value, weight, status, evidence
                ) VALUES ($1, $2, $3, 'bad_axis', 'manipulation', 0.5, 0.2, 'ok', 'forbidden')
                """,
                uuid.uuid4(),
                uid,
                aid,
            )
    finally:
        await conn.close()

    # Downgrade to 0001 and re-upgrade to head cleanly
    _run_alembic("downgrade", "0001_initial_schema")
    conn = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.db_password.get_secret_value(),
        database=migrated_test_db,
    )
    try:
        cols = await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'analyses'"
        )
        assert "manipulation_probability" in {r["column_name"] for r in cols}
    finally:
        await conn.close()

    _run_alembic("upgrade", "head")
