"""Idempotent development seed script for AIDetector v2 (`make seed-dev`).

Creates 5 demo accounts covering all v2 roles (`admin`, `reviewer` [owner], `author`,
`member`, `guest`) plus 1 demo workspace, 1 open campaign, and sample folder/tag.

SECURITY GUARD: Strictly refuses to run unless `APP_ENV == "dev"`.
Run inside backend container:
    docker compose exec -T backend python - < scripts/seed_dev.py
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import PasswordHasher
from app.db.session import create_engine_from_settings
from app.models.campaign import Campaign
from app.models.document import Folder, Tag
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# Dev-only demo password (never used in production; script refuses APP_ENV != 'dev')
_DEV_DEMO_PASSWORD = "DevSeed-Password!2026"  # gitleaks:allow
_DEMO_WS_SLUG = "khoa-cntt-demo-v2"

_DEMO_ACCOUNTS: list[tuple[str, str, str, str, bool]] = [
    # (email, display_name, system_role, workspace_role, is_owner)
    ("admin@aidetector.dev", "Quản trị viên Demo", "admin", "reviewer", False),
    ("reviewer@aidetector.dev", "TS. Nguyễn Kiểm Duyệt", "user", "reviewer", True),
    ("author@aidetector.dev", "Sinh viên Nộp Bài", "user", "author", False),
    ("member@aidetector.dev", "Thành viên Xem Nội Bộ", "user", "member", False),
    ("guest@aidetector.dev", "Khách Mời Read-Only", "user", "guest", False),
]


async def _seed() -> None:
    settings = get_settings()
    if settings.app_env.lower() != "dev":
        print(
            f"[ERROR] seed_dev.py is strictly restricted to APP_ENV=dev (current: {settings.app_env}).",
            file=sys.stderr,
        )
        sys.exit(1)

    engine = create_engine_from_settings(settings)
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    hasher = PasswordHasher()
    pw_hash = hasher.hash(_DEV_DEMO_PASSWORD)
    now = datetime.now(UTC)

    try:
        async with session_factory() as session:
            users_by_email: dict[str, User] = {}
            for email, display_name, system_role, _ws_role, _is_owner in _DEMO_ACCOUNTS:
                user = await session.scalar(select(User).where(User.email == email))
                if user is None:
                    user = User(
                        email=email,
                        password_hash=pw_hash,
                        display_name=display_name,
                        system_role=system_role,
                        email_verified_at=now,
                        timezone="Asia/Ho_Chi_Minh",
                        locale="vi",
                        status="active",
                    )
                    session.add(user)
                    await session.flush()
                else:
                    user.system_role = system_role
                    user.display_name = display_name
                    user.email_verified_at = user.email_verified_at or now
                    user.status = "active"
                users_by_email[email] = user

            owner = users_by_email["reviewer@aidetector.dev"]
            ws = await session.scalar(select(Workspace).where(Workspace.slug == _DEMO_WS_SLUG))
            if ws is None:
                ws = Workspace(
                    name="Khoa CNTT — Demo v2",
                    slug=_DEMO_WS_SLUG,
                    workspace_type="department",
                    timezone="Asia/Ho_Chi_Minh",
                    description="Workspace mẫu phục vụ kiểm thử và demo AIDetector v2.",
                    default_ai_flag_threshold=70,
                    default_similarity_flag_threshold=40,
                    retention_days=30,
                    created_by=owner.id,
                )
                session.add(ws)
                await session.flush()

            for email, _name, _sys_role, ws_role, is_owner in _DEMO_ACCOUNTS:
                user = users_by_email[email]
                member = await session.scalar(
                    select(WorkspaceMember).where(
                        WorkspaceMember.workspace_id == ws.id,
                        WorkspaceMember.user_id == user.id,
                    )
                )
                if member is None:
                    session.add(
                        WorkspaceMember(
                            workspace_id=ws.id,
                            user_id=user.id,
                            role=ws_role,
                            is_owner=is_owner,
                        )
                    )

            camp_title = "Đợt nộp Đồ án Cơ sở — Học kỳ Mẫu"
            camp = await session.scalar(
                select(Campaign).where(
                    Campaign.workspace_id == ws.id,
                    Campaign.title == camp_title,
                )
            )
            if camp is None:
                session.add(
                    Campaign(
                        workspace_id=ws.id,
                        title=camp_title,
                        description="Đợt nộp mẫu đang mở để thử tải tệp PDF/DOCX/ảnh, phân tích AI và kiểm duyệt.",
                        status="open",
                        start_at=now - timedelta(days=1),
                        deadline=now + timedelta(days=14),
                        end_at=now + timedelta(days=21),
                        allow_late_submission=True,
                        allowed_mime_types=[
                            "application/pdf",
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                            "image/jpeg",
                            "image/png",
                            "image/webp",
                        ],
                        max_file_size_mb=20,
                        max_files_per_submission=5,
                        allow_resubmission=True,
                        max_resubmissions=3,
                        auto_scan=True,
                        ai_flag_threshold=70,
                        similarity_flag_threshold=40,
                        created_by=owner.id,
                    )
                )

            folder = await session.scalar(
                select(Folder).where(
                    Folder.workspace_id == ws.id,
                    Folder.name == "Tài liệu Mẫu",
                )
            )
            if folder is None:
                session.add(
                    Folder(
                        workspace_id=ws.id,
                        name="Tài liệu Mẫu",
                        created_by=owner.id,
                    )
                )

            tag = await session.scalar(
                select(Tag).where(
                    Tag.workspace_id == ws.id,
                    Tag.name == "demo-v2",
                )
            )
            if tag is None:
                session.add(
                    Tag(
                        workspace_id=ws.id,
                        name="demo-v2",
                        color="indigo",
                        created_by=owner.id,
                    )
                )

            await session.commit()

        print("[OK] AIDetector v2 dev seed completed cleanly.")
        print(f"     Workspace : Khoa CNTT — Demo v2 (slug: {_DEMO_WS_SLUG})")
        print(f"     Password  : {_DEV_DEMO_PASSWORD}")
        for email, _name, sys_role, ws_role, is_owner in _DEMO_ACCOUNTS:
            owner_tag = " [owner]" if is_owner else ""
            print(f"     - {email:<28} system={sys_role:<5} workspace={ws_role}{owner_tag}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_seed())
