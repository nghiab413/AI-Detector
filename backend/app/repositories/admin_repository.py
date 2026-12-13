"""Layer 4: SQLAlchemy repository for Phase 13 Analytics & Admin User Management."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import desc, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analysis import Analysis
from app.models.auth_v2 import LoginEvent
from app.models.campaign import Campaign
from app.models.document import Document, DocumentVersion
from app.models.job import Job
from app.models.refresh_token import RefreshToken
from app.models.review import Review
from app.models.sharing_export_api import ApiKey
from app.models.similarity import SimilarityResult
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember


@dataclass(frozen=True, slots=True)
class AnalyticsDocRow:
    """Flattened document/version/analysis/similarity row for timezone-aware analytics."""

    doc_id: uuid.UUID
    workspace_id: uuid.UUID
    workspace_name: str
    campaign_id: uuid.UUID | None
    campaign_title: str | None
    campaign_ai_threshold: int
    owner_id: uuid.UUID
    owner_label: str
    submission_status: str
    is_late: bool
    created_at: datetime
    size_bytes: int
    ai_probability: float | None
    similarity_score: float | None


@dataclass(frozen=True, slots=True)
class AdminUserRow:
    """Admin user directory row with workspace count and last login timestamp."""

    user: User
    workspace_count: int
    last_login_at: datetime | None


class AdminRepository:
    """Sole SQLAlchemy access layer for Analytics & Admin User operations (never commits)."""

    async def load_analytics_docs(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID | None = None,
        owner_id: uuid.UUID | None = None,
        date_from: datetime,
        date_to: datetime,
    ) -> list[AnalyticsDocRow]:
        """Load non-deleted documents within `[date_from, date_to]` with latest AI & Similarity."""
        stmt = (
            select(Document, Workspace, Campaign, User, DocumentVersion)
            .join(Workspace, Workspace.id == Document.workspace_id)
            .outerjoin(Campaign, Campaign.id == Document.campaign_id)
            .join(User, User.id == Document.owner_id)
            .outerjoin(DocumentVersion, DocumentVersion.id == Document.current_version_id)
            .where(
                Document.deleted_at.is_(None),
                Document.created_at >= date_from,
                Document.created_at <= date_to,
            )
        )
        if workspace_id is not None:
            stmt = stmt.where(Document.workspace_id == workspace_id)
        if owner_id is not None:
            stmt = stmt.where(Document.owner_id == owner_id)

        raw_rows = (await session.execute(stmt.order_by(Document.created_at.asc()))).all()
        version_ids = [ver.id for _d, _w, _c, _u, ver in raw_rows if ver is not None]

        ai_map: dict[uuid.UUID, float] = {}
        sim_map: dict[uuid.UUID, float] = {}
        if version_ids:
            a_stmt = (
                select(Analysis.document_version_id, Analysis.ai_probability)
                .where(
                    Analysis.document_version_id.in_(version_ids),
                    Analysis.status == "done",
                    Analysis.ai_probability.is_not(None),
                )
                .order_by(Analysis.run_no.asc(), Analysis.created_at.asc())
            )
            for vid, prob in (await session.execute(a_stmt)).all():
                if vid is not None and prob is not None:
                    ai_map[vid] = float(prob)

            s_stmt = (
                select(
                    SimilarityResult.document_version_id,
                    SimilarityResult.effective_similarity_score,
                    SimilarityResult.similarity_score,
                )
                .where(
                    SimilarityResult.document_version_id.in_(version_ids),
                    SimilarityResult.status == "completed",
                )
                .order_by(SimilarityResult.created_at.asc())
            )
            for vid, eff_s, raw_s in (await session.execute(s_stmt)).all():
                val = eff_s if eff_s is not None else raw_s
                if val is not None:
                    sim_map[vid] = float(val)

        out: list[AnalyticsDocRow] = []
        for doc, ws, camp, owner, ver in raw_rows:
            threshold = (
                int(camp.ai_flag_threshold)
                if camp is not None and camp.ai_flag_threshold is not None
                else int(ws.default_ai_flag_threshold)
            )
            out.append(
                AnalyticsDocRow(
                    doc_id=doc.id,
                    workspace_id=ws.id,
                    workspace_name=ws.name,
                    campaign_id=camp.id if camp is not None else None,
                    campaign_title=camp.title if camp is not None else None,
                    campaign_ai_threshold=threshold,
                    owner_id=owner.id,
                    owner_label=owner.display_name or owner.email,
                    submission_status=doc.submission_status,
                    is_late=bool(doc.is_late),
                    created_at=doc.created_at,
                    size_bytes=int(ver.size_bytes) if ver is not None else 0,
                    ai_probability=ai_map.get(ver.id) if ver is not None else None,
                    similarity_score=sim_map.get(ver.id) if ver is not None else None,
                )
            )
        return out

    async def load_avg_review_sla_hours(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID | None,
        owner_id: uuid.UUID | None,
        date_from: datetime,
        date_to: datetime,
    ) -> float | None:
        """Compute average hours between document creation and first review decision."""
        stmt = (
            select(Document.created_at, Review.created_at)
            .join(Review, Review.document_id == Document.id)
            .where(
                Document.deleted_at.is_(None),
                Document.created_at >= date_from,
                Document.created_at <= date_to,
            )
        )
        if workspace_id is not None:
            stmt = stmt.where(Document.workspace_id == workspace_id)
        if owner_id is not None:
            stmt = stmt.where(Document.owner_id == owner_id)
        pairs = (await session.execute(stmt)).all()
        if not pairs:
            return None
        deltas: list[float] = [
            max(0.0, float((rev_at - doc_at).total_seconds()) / 3600.0) for doc_at, rev_at in pairs
        ]
        return float(round(sum(deltas) / len(deltas), 2))

    async def load_system_entity_counts(self, session: AsyncSession) -> tuple[int, int, int, int]:
        """Return `(total_users, active_users, total_workspaces, total_campaigns)`."""
        total_users = int((await session.execute(select(func.count(User.id)))).scalar_one() or 0)
        active_users = int(
            (
                await session.execute(select(func.count(User.id)).where(User.is_active.is_(True)))
            ).scalar_one()
            or 0
        )
        total_ws = int((await session.execute(select(func.count(Workspace.id)))).scalar_one() or 0)
        total_camps = int(
            (await session.execute(select(func.count(Campaign.id)))).scalar_one() or 0
        )
        return total_users, active_users, total_ws, total_camps

    async def load_queue_jobs_in_range(
        self, session: AsyncSession, *, date_from: datetime, date_to: datetime
    ) -> list[Job]:
        """Load background jobs created in `[date_from, date_to]` for queue health stats."""
        stmt = select(Job).where(Job.created_at >= date_from, Job.created_at <= date_to)
        return list((await session.execute(stmt)).scalars().all())

    # ── Admin User Management ────────────────────────────────────────────────

    async def list_users_admin(
        self,
        session: AsyncSession,
        *,
        search: str | None = None,
        system_role: str | None = None,
        is_active: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AdminUserRow], int]:
        """List users with optional search, role, and active filters."""
        filters = []
        if search and search.strip():
            like = f"%{search.strip()}%"
            filters.append(or_(User.email.ilike(like), User.display_name.ilike(like)))
        if system_role in ("admin", "user"):
            filters.append(User.system_role == system_role)
        if is_active is not None:
            filters.append(User.is_active.is_(is_active))

        total = int(
            (await session.execute(select(func.count(User.id)).where(*filters))).scalar_one() or 0
        )
        users = list(
            (
                await session.execute(
                    select(User)
                    .where(*filters)
                    .order_by(desc(User.created_at))
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        if not users:
            return [], total

        user_ids = [u.id for u in users]
        ws_counts_rows = (
            await session.execute(
                select(WorkspaceMember.user_id, func.count(WorkspaceMember.workspace_id))
                .where(WorkspaceMember.user_id.in_(user_ids))
                .group_by(WorkspaceMember.user_id)
            )
        ).all()
        ws_counts = {uid: int(cnt) for uid, cnt in ws_counts_rows}

        login_rows = (
            await session.execute(
                select(LoginEvent.user_id, func.max(LoginEvent.created_at))
                .where(LoginEvent.user_id.in_(user_ids), LoginEvent.outcome == "success")
                .group_by(LoginEvent.user_id)
            )
        ).all()
        last_logins = {uid: ts for uid, ts in login_rows if uid is not None}

        return (
            [
                AdminUserRow(
                    user=u,
                    workspace_count=ws_counts.get(u.id, 0),
                    last_login_at=last_logins.get(u.id),
                )
                for u in users
            ],
            total,
        )

    async def get_user_by_id(self, session: AsyncSession, *, user_id: uuid.UUID) -> User | None:
        """Fetch user ORM row by primary key."""
        return await session.get(User, user_id)

    async def count_active_admins(self, session: AsyncSession) -> int:
        """Count active system admins to prevent locking/demoting the last admin."""
        stmt = select(func.count(User.id)).where(
            User.system_role == "admin",
            User.is_active.is_(True),
        )
        return int((await session.execute(stmt)).scalar_one() or 0)

    async def revoke_all_user_sessions(self, session: AsyncSession, *, user_id: uuid.UUID) -> int:
        """Revoke all active refresh tokens belonging to `user_id`."""
        now = datetime.now(UTC)
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        res = await session.execute(stmt)
        return int(getattr(res, "rowcount", 0) or 0)

    async def revoke_all_user_api_keys(self, session: AsyncSession, *, user_id: uuid.UUID) -> int:
        """Revoke all active personal API keys belonging to `user_id`."""
        now = datetime.now(UTC)
        stmt = (
            update(ApiKey)
            .where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        res = await session.execute(stmt)
        return int(getattr(res, "rowcount", 0) or 0)

    async def get_user_activity_summary(
        self, session: AsyncSession, *, user_id: uuid.UUID, limit: int = 30
    ) -> tuple[int, int, list[LoginEvent]]:
        """Return `(active_sessions_count, active_api_keys_count, recent_login_events)`."""
        now = datetime.now(UTC)
        sess_cnt = int(
            (
                await session.execute(
                    select(func.count(RefreshToken.id)).where(
                        RefreshToken.user_id == user_id,
                        RefreshToken.revoked_at.is_(None),
                        RefreshToken.expires_at > now,
                    )
                )
            ).scalar_one()
            or 0
        )
        key_cnt = int(
            (
                await session.execute(
                    select(func.count(ApiKey.id)).where(
                        ApiKey.user_id == user_id,
                        ApiKey.revoked_at.is_(None),
                    )
                )
            ).scalar_one()
            or 0
        )
        events = list(
            (
                await session.execute(
                    select(LoginEvent)
                    .where(LoginEvent.user_id == user_id)
                    .order_by(desc(LoginEvent.created_at))
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return sess_cnt, key_cnt, events
