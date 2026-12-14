"""Layer 3: Role-scoped Analytics service with Redis short-TTL cache and timezone bucketing."""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from http import HTTPStatus
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.repositories.admin_repository import AdminRepository, AnalyticsDocRow
from app.schemas.admin_analytics import (
    AdminOverviewAnalyticsOut,
    ClassificationBreakdown,
    DailyCountPoint,
    QueueStatsOut,
    TopActivityItem,
    WorkspaceAnalyticsOut,
)

logger = structlog.get_logger(__name__)

DEFAULT_ANALYTICS_TZ = "Asia/Ho_Chi_Minh"
MAX_ANALYTICS_SPAN_DAYS = 180


def _resolve_date_range(
    *,
    date_from_str: str | None,
    date_to_str: str | None,
    tz_name: str | None,
) -> tuple[ZoneInfo, date, date, datetime, datetime]:
    """Parse timezone & `[date_from, date_to]` bounds (defaults to last 30 days)."""
    resolved_tz_name = (tz_name or DEFAULT_ANALYTICS_TZ).strip()
    try:
        tz = ZoneInfo(resolved_tz_name)
    except ZoneInfoNotFoundError as exc:
        raise AppError(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            code="INVALID_TIMEZONE",
            message="Múi giờ không hợp lệ.",
            message_key="INVALID_TIMEZONE",
        ) from exc

    today_local = datetime.now(tz).date()
    try:
        end_date = date.fromisoformat(date_to_str) if date_to_str else today_local
        start_date = (
            date.fromisoformat(date_from_str) if date_from_str else (end_date - timedelta(days=29))
        )
    except ValueError as exc:
        raise AppError(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            code="VALIDATION_ERROR",
            message="Định dạng ngày phải là YYYY-MM-DD.",
            message_key="VALIDATION_ERROR",
        ) from exc

    if start_date > end_date or (end_date - start_date).days > MAX_ANALYTICS_SPAN_DAYS:
        raise AppError(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            code="VALIDATION_ERROR",
            message="Khoảng thời gian thống kê không hợp lệ (tối đa 180 ngày).",
            message_key="VALIDATION_ERROR",
        )

    start_utc = datetime.combine(start_date, time.min, tzinfo=tz).astimezone(UTC)
    end_utc = datetime.combine(end_date, time.max, tzinfo=tz).astimezone(UTC)
    return tz, start_date, end_date, start_utc, end_utc


def _classify_ai_row(row: AnalyticsDocRow) -> str:
    """Classify a document into `clean`, `suspicious`, `flagged`, or `unscored` using AI axis."""
    if row.ai_probability is None:
        return "unscored"
    threshold = float(row.campaign_ai_threshold)
    suspicious_floor = max(30.0, threshold * 0.5)
    if row.ai_probability >= threshold:
        return "flagged"
    if row.ai_probability >= suspicious_floor:
        return "suspicious"
    return "clean"


@dataclass
class _CountBucket:
    label: str
    total: int = 0
    flagged: int = 0


def _aggregate_docs(
    rows: list[AnalyticsDocRow],
    *,
    tz: ZoneInfo,
    start_date: date,
    end_date: date,
) -> tuple[
    ClassificationBreakdown,
    list[DailyCountPoint],
    int,
    float | None,
    float | None,
    dict[uuid.UUID, tuple[str, int, int]],
    dict[uuid.UUID, tuple[str, int, int]],
    dict[uuid.UUID, tuple[str, int, int]],
]:
    clean = suspicious = flagged = unscored = 0
    storage_bytes = 0
    ai_vals: list[float] = []
    sim_vals: list[float] = []

    day_buckets: dict[str, list[int]] = {}
    cursor = start_date
    while cursor <= end_date:
        day_buckets[cursor.isoformat()] = [0, 0, 0, 0]  # total, clean, suspicious, flagged
        cursor += timedelta(days=1)

    camp_counts: dict[uuid.UUID, _CountBucket] = {}
    user_counts: dict[uuid.UUID, _CountBucket] = {}
    ws_counts: dict[uuid.UUID, _CountBucket] = {}

    for row in rows:
        storage_bytes += row.size_bytes
        if row.ai_probability is not None:
            ai_vals.append(row.ai_probability)
        if row.similarity_score is not None:
            sim_vals.append(row.similarity_score)

        cat = _classify_ai_row(row)
        is_flagged = cat == "flagged"
        if cat == "clean":
            clean += 1
        elif cat == "suspicious":
            suspicious += 1
        elif cat == "flagged":
            flagged += 1
        else:
            unscored += 1

        local_day = row.created_at.astimezone(tz).date().isoformat()
        if local_day in day_buckets:
            day_buckets[local_day][0] += 1
            if cat == "clean":
                day_buckets[local_day][1] += 1
            elif cat == "suspicious":
                day_buckets[local_day][2] += 1
            elif cat == "flagged":
                day_buckets[local_day][3] += 1

        if row.campaign_id is not None:
            entry = camp_counts.setdefault(
                row.campaign_id,
                _CountBucket(label=row.campaign_title or str(row.campaign_id)[:8]),
            )
            entry.total += 1
            if is_flagged:
                entry.flagged += 1

        u_entry = user_counts.setdefault(row.owner_id, _CountBucket(label=row.owner_label))
        u_entry.total += 1
        if is_flagged:
            u_entry.flagged += 1

        w_entry = ws_counts.setdefault(row.workspace_id, _CountBucket(label=row.workspace_name))
        w_entry.total += 1
        if is_flagged:
            w_entry.flagged += 1

    series = [
        DailyCountPoint(date=d, total=vals[0], clean=vals[1], suspicious=vals[2], flagged=vals[3])
        for d, vals in day_buckets.items()
    ]
    avg_ai = round(sum(ai_vals) / len(ai_vals), 2) if ai_vals else None
    avg_sim = round(sum(sim_vals) / len(sim_vals), 2) if sim_vals else None

    camps_out = {k: (v.label, v.total, v.flagged) for k, v in camp_counts.items()}
    users_out = {k: (v.label, v.total, v.flagged) for k, v in user_counts.items()}
    ws_out = {k: (v.label, v.total, v.flagged) for k, v in ws_counts.items()}
    return (
        ClassificationBreakdown(
            clean=clean, suspicious=suspicious, flagged=flagged, unscored=unscored
        ),
        series,
        storage_bytes,
        avg_ai,
        avg_sim,
        camps_out,
        users_out,
        ws_out,
    )


def _top_items(
    mapping: dict[uuid.UUID, tuple[str, int, int]], *, limit: int = 8
) -> list[TopActivityItem]:
    ordered = sorted(mapping.items(), key=lambda kv: (-kv[1][1], kv[1][0]))[:limit]
    return [
        TopActivityItem(id=item_id, label=label, submissions_count=cnt, flagged_count=fl)
        for item_id, (label, cnt, fl) in ordered
    ]


class AnalyticsService:
    """Compute role-scoped analytics (Personal, Workspace, System Admin) with short Redis cache."""

    def __init__(
        self,
        *,
        settings: Settings,
        redis: Redis | None = None,
        repo: AdminRepository | None = None,
    ) -> None:
        self._settings = settings
        self._redis = redis
        self._repo = repo or AdminRepository()

    async def get_workspace_or_personal_analytics(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID | None,
        owner_id: uuid.UUID | None,
        date_from: str | None = None,
        date_to: str | None = None,
        tz_name: str | None = None,
    ) -> WorkspaceAnalyticsOut:
        """Compute analytics strictly scoped to a workspace (Reviewer) or owner (Author)."""
        tz, start_d, end_d, start_utc, end_utc = _resolve_date_range(
            date_from_str=date_from, date_to_str=date_to, tz_name=tz_name
        )
        scope_tag = f"ws:{workspace_id}" if workspace_id else f"me:{owner_id}"
        cache_key = f"analytics:v1:{scope_tag}:{start_d.isoformat()}:{end_d.isoformat()}:{tz.key}"
        if self._redis is not None:
            try:
                cached = await self._redis.get(cache_key)
                if cached:
                    return WorkspaceAnalyticsOut.model_validate_json(cached)
            except Exception:
                logger.warning("analytics_cache_read_failed", key=cache_key)

        rows = await self._repo.load_analytics_docs(
            session,
            workspace_id=workspace_id,
            owner_id=owner_id,
            date_from=start_utc,
            date_to=end_utc,
        )
        breakdown, series, storage_bytes, avg_ai, avg_sim, camps, users, _ws = _aggregate_docs(
            rows, tz=tz, start_date=start_d, end_date=end_d
        )
        total_docs = len(rows)
        late_cnt = sum(1 for r in rows if r.is_late)
        late_rate = round((late_cnt / total_docs) * 100.0, 2) if total_docs else 0.0
        approved_cnt = sum(1 for r in rows if r.submission_status == "approved")
        rejected_cnt = sum(1 for r in rows if r.submission_status == "rejected")
        appealed_cnt = sum(1 for r in rows if r.submission_status == "appealed")
        sla_hours = await self._repo.load_avg_review_sla_hours(
            session,
            workspace_id=workspace_id,
            owner_id=owner_id,
            date_from=start_utc,
            date_to=end_utc,
        )

        result = WorkspaceAnalyticsOut(
            scope="workspace" if workspace_id is not None else "personal",
            workspace_id=workspace_id,
            timezone=tz.key,
            date_from=start_d.isoformat(),
            date_to=end_d.isoformat(),
            total_documents=total_docs,
            storage_bytes=storage_bytes,
            ai_classification=breakdown,
            avg_ai_probability=avg_ai,
            avg_similarity_score=avg_sim,
            late_rate_pct=late_rate,
            approved_count=approved_cnt,
            rejected_count=rejected_cnt,
            appealed_count=appealed_cnt,
            avg_review_sla_hours=sla_hours,
            daily_series=series,
            top_campaigns=_top_items(camps),
            top_users=_top_items(users) if workspace_id is not None else [],
        )
        if self._redis is not None:
            try:
                await self._redis.set(
                    cache_key,
                    result.model_dump_json(),
                    ex=self._settings.analytics_cache_ttl_seconds,
                )
            except Exception:
                logger.warning("analytics_cache_write_failed", key=cache_key)
        return result

    async def get_admin_overview(
        self,
        session: AsyncSession,
        *,
        date_from: str | None = None,
        date_to: str | None = None,
        tz_name: str | None = None,
    ) -> AdminOverviewAnalyticsOut:
        """Compute system-wide operational & integrity analytics for System Admins."""
        tz, start_d, end_d, start_utc, end_utc = _resolve_date_range(
            date_from_str=date_from, date_to_str=date_to, tz_name=tz_name
        )
        cache_key = f"analytics:v1:admin:{start_d.isoformat()}:{end_d.isoformat()}:{tz.key}"
        if self._redis is not None:
            try:
                cached = await self._redis.get(cache_key)
                if cached:
                    return AdminOverviewAnalyticsOut.model_validate_json(cached)
            except Exception:
                logger.warning("analytics_cache_read_failed", key=cache_key)

        (
            total_users,
            active_users,
            total_ws,
            total_camps,
        ) = await self._repo.load_system_entity_counts(session)
        rows = await self._repo.load_analytics_docs(session, date_from=start_utc, date_to=end_utc)
        breakdown, series, storage_bytes, _ai, _sim, _camps, users, workspaces = _aggregate_docs(
            rows, tz=tz, start_date=start_d, end_date=end_d
        )

        jobs = await self._repo.load_queue_jobs_in_range(
            session, date_from=start_utc, date_to=end_utc
        )
        queue_groups: dict[str, list[object]] = defaultdict(list)
        for j in jobs:
            queue_groups[j.queue_name].append(j)

        queues_out: list[QueueStatsOut] = []
        for q_name in ("analysis", "default"):
            q_jobs = [j for j in jobs if j.queue_name == q_name]
            q_queued = sum(1 for j in q_jobs if j.status == "queued")
            q_running = sum(1 for j in q_jobs if j.status == "running")
            q_done = sum(1 for j in q_jobs if j.status == "completed")
            q_failed = sum(1 for j in q_jobs if j.status == "failed")
            terminal = q_done + q_failed
            fail_rate = round((q_failed / terminal) * 100.0, 2) if terminal else 0.0
            durations = [
                max(0.0, (j.finished_at - j.started_at).total_seconds())
                for j in q_jobs
                if j.started_at is not None and j.finished_at is not None
            ]
            avg_dur = round(sum(durations) / len(durations), 2) if durations else None
            queues_out.append(
                QueueStatsOut(
                    queue_name=q_name,
                    queued=q_queued,
                    running=q_running,
                    completed=q_done,
                    failed=q_failed,
                    failure_rate_pct=fail_rate,
                    avg_duration_seconds=avg_dur,
                )
            )

        result = AdminOverviewAnalyticsOut(
            timezone=tz.key,
            date_from=start_d.isoformat(),
            date_to=end_d.isoformat(),
            total_users=total_users,
            active_users=active_users,
            total_workspaces=total_ws,
            total_campaigns=total_camps,
            total_documents=len(rows),
            storage_bytes=storage_bytes,
            ai_classification=breakdown,
            daily_series=series,
            queues=queues_out,
            top_workspaces=_top_items(workspaces),
            top_users=_top_items(users),
        )
        if self._redis is not None:
            try:
                await self._redis.set(
                    cache_key,
                    result.model_dump_json(),
                    ex=self._settings.analytics_cache_ttl_seconds,
                )
            except Exception:
                logger.warning("analytics_cache_write_failed", key=cache_key)
        return result
