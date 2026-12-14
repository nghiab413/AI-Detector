"""HTTP-agnostic Campaign & Calendar service (Phase 6)."""

import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.policy import AccessScope
from app.models.campaign import Campaign
from app.models.user import User
from app.repositories.campaign_repository import CampaignRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.system_settings_repository import SystemSettingsRepository
from app.repositories.workspace_access_repository import WorkspaceAccessRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.calendar import (
    CalendarEventOut,
    CalendarEventsResponse,
    CampaignStatsSummary,
    SchedulePatchRequest,
    validate_iana_timezone,
)
from app.schemas.campaign import (
    CampaignCreateRequest,
    CampaignOut,
    CampaignStatusLiteral,
    CampaignUpdateRequest,
    PaginatedCampaigns,
    format_campaign_etag,
)
from app.schemas.common import ErrorDetail
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.auth_emails import (
    OutgoingEmail,
    build_campaign_schedule_email,
    dispatch_outgoing_emails,
)
from app.services.queue import JobQueueService

_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"open", "archived"}),
    "open": frozenset({"closed", "archived"}),
    "closed": frozenset({"open", "archived"}),
    "archived": frozenset(),
}

_ETAG_RE = re.compile(r'^(?:W/)?"campaign-([0-9a-fA-F-]{36})-v([1-9][0-9]{0,8})"$')


def allowed_statuses_for_scope(scope: AccessScope) -> tuple[str, ...]:
    """Return campaign statuses visible to caller according to RBAC role."""
    if scope.system_role == "admin" or scope.workspace_role == "reviewer":
        return ("draft", "open", "closed", "archived")
    if scope.workspace_role == "guest":
        return ("open",)
    return ("open", "closed")


def parse_campaign_etag(raw_header: str | None, expected_campaign_id: uuid.UUID) -> int:
    """Parse strict weak/strong campaign ETag header or raise 428 PRECONDITION_REQUIRED."""
    if raw_header is None or not raw_header.strip():
        raise AppError(
            status_code=HTTPStatus.PRECONDITION_REQUIRED,
            code="PRECONDITION_REQUIRED",
            message="Thiếu header If-Match (ETag) để cập nhật lịch đồng thời.",
            message_key="PRECONDITION_REQUIRED",
        )
    candidate = raw_header.strip()
    match = _ETAG_RE.match(candidate)
    if match is None:
        raise AppError(
            status_code=HTTPStatus.PRECONDITION_REQUIRED,
            code="PRECONDITION_REQUIRED",
            message="Header If-Match (ETag) không hợp lệ.",
            message_key="PRECONDITION_REQUIRED",
        )
    try:
        parsed_cid = uuid.UUID(match.group(1))
    except ValueError as exc:
        raise AppError(
            status_code=HTTPStatus.PRECONDITION_REQUIRED,
            code="PRECONDITION_REQUIRED",
            message="Header If-Match (ETag) không hợp lệ.",
            message_key="PRECONDITION_REQUIRED",
        ) from exc
    if parsed_cid != expected_campaign_id:
        raise AppError(
            status_code=HTTPStatus.PRECONDITION_REQUIRED,
            code="PRECONDITION_REQUIRED",
            message="Header If-Match không khớp với đợt thu nhận đang thao tác.",
            message_key="PRECONDITION_REQUIRED",
        )
    return int(match.group(2))


def escape_ics_text(raw: str) -> str:
    """Sanitize and escape text fields per RFC 5545 to prevent iCalendar injection."""
    no_ctrl = "".join(ch if (ch >= " " and ch != "\x7f") else " " for ch in raw)
    collapsed = " ".join(no_ctrl.split())
    return collapsed.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")


def _fold_ics_line(line: str) -> str:
    """Fold RFC 5545 lines to <= 75 ASCII characters safely."""
    if len(line) <= 75:
        return line
    chunks: list[str] = [line[:75]]
    pos = 75
    while pos < len(line):
        chunks.append(f" {line[pos : pos + 74]}")
        pos += 74
    return "\r\n".join(chunks)


def _format_ics_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def to_campaign_out(campaign: Campaign) -> CampaignOut:
    """Map Campaign ORM instance cleanly to API response DTO."""
    return CampaignOut(
        id=campaign.id,
        workspace_id=campaign.workspace_id,
        title=campaign.title,
        description=campaign.description,
        status=campaign.status,
        start_at=campaign.start_at,
        deadline=campaign.deadline,
        end_at=campaign.end_at,
        allow_late_submission=campaign.allow_late_submission,
        allowed_mime_types=list(campaign.allowed_mime_types),
        max_file_size_mb=campaign.max_file_size_mb,
        max_files_per_submission=campaign.max_files_per_submission,
        allow_resubmission=campaign.allow_resubmission,
        max_resubmissions=campaign.max_resubmissions,
        auto_scan=campaign.auto_scan,
        require_ai_disclosure=campaign.require_ai_disclosure,
        blind_grading=campaign.blind_grading,
        ai_flag_threshold=campaign.ai_flag_threshold,
        similarity_flag_threshold=campaign.similarity_flag_threshold,
        similarity_exclude_quotes=bool(campaign.similarity_exclude_quotes),
        similarity_exclude_references=bool(campaign.similarity_exclude_references),
        similarity_author_visible=bool(campaign.similarity_author_visible),
        appeal_window_days=campaign.appeal_window_days,
        color=campaign.color,
        version=campaign.version,
        etag=format_campaign_etag(campaign.id, campaign.version),
        created_by=campaign.created_by,
        created_at=campaign.created_at,
        updated_at=campaign.updated_at,
    )


class CampaignService:
    """Business logic for campaigns, file policies, optimistic schedule updates, & .ics export."""

    def __init__(
        self,
        *,
        settings: Settings,
        audit: AuditService,
        queue: JobQueueService | None = None,
        repo: CampaignRepository | None = None,
        doc_repo: DocumentRepository | None = None,
        settings_repo: SystemSettingsRepository | None = None,
        access_repo: WorkspaceAccessRepository | None = None,
    ) -> None:
        self._settings = settings
        self._audit = audit
        self._queue = queue
        self._repo = repo or CampaignRepository()
        self._docs = doc_repo or DocumentRepository()
        self._settings_repo = settings_repo or SystemSettingsRepository()
        self._access_repo = access_repo or WorkspaceAccessRepository()

    async def dispatch_emails(self, emails: Sequence[OutgoingEmail]) -> None:
        """Dispatch scheduled notification emails after transaction commit."""
        await dispatch_outgoing_emails(self._queue, emails)

    async def _enforce_upload_limit(self, session: AsyncSession, size_mb: int) -> None:
        limit = await self._settings_repo.get_max_upload_size_mb(
            session, default=self._settings.default_max_upload_size_mb
        )
        if size_mb > limit:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="CAMPAIGN_UPLOAD_LIMIT_EXCEEDED",
                message=f"Dung lượng tệp tối đa vượt quá giới hạn hệ thống ({limit} MB).",
                message_key="CAMPAIGN_UPLOAD_LIMIT_EXCEEDED",
            )

    async def _build_schedule_notifications(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        campaign: Campaign,
        workspace_name: str,
        workspace_tz: str,
    ) -> list[OutgoingEmail]:
        if campaign.status == "draft":
            return []
        authors = await self._repo.list_active_workspace_authors(
            session, scope=scope, exclude_user_id=actor.id
        )
        if not authors:
            return []
        dedupe_key = f"campaign.schedule:{campaign.id}:v{campaign.version}"
        tz = ZoneInfo(validate_iana_timezone(workspace_tz))
        local_deadline = campaign.deadline.astimezone(tz).strftime("%Y-%m-%d %H:%M (%Z)")
        link_path = f"/workspaces/{campaign.workspace_id}/campaigns/{campaign.id}"

        rows: list[dict[str, object]] = []
        emails: list[OutgoingEmail] = []
        for author in authors:
            is_en = author.locale == "en"
            title = (
                f"Schedule updated: {campaign.title}"
                if is_en
                else f"Cập nhật lịch nộp: {campaign.title}"
            )
            body = (
                f"Deadline updated to {local_deadline} in {workspace_name}."
                if is_en
                else f"Hạn nộp mới là {local_deadline} tại {workspace_name}."
            )
            rows.append(
                {
                    "user_id": author.id,
                    "event_type": "campaign.schedule_updated",
                    "title": title[:200],
                    "body": body,
                    "link_path": link_path,
                    "metadata_json": {
                        "campaign_id": str(campaign.id),
                        "version": campaign.version,
                        "deadline": campaign.deadline.isoformat(),
                    },
                    "dedupe_key": dedupe_key,
                }
            )
            emails.append(
                build_campaign_schedule_email(
                    to_email=author.email,
                    workspace_name=workspace_name,
                    campaign_title=campaign.title,
                    workspace_id=str(campaign.workspace_id),
                    campaign_id=str(campaign.id),
                    deadline_display=local_deadline,
                    public_origin=self._settings.public_origin,
                    locale=author.locale,
                )
            )
        await self._repo.insert_notifications_deduped(session, scope=scope, rows=rows)
        return emails

    async def create_campaign(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        payload: CampaignCreateRequest,
        ctx: RequestContext,
    ) -> tuple[CampaignOut, list[OutgoingEmail]]:
        """Create a campaign inside `scope.workspace_id` and optionally notify if status=='open'."""
        ws = await self._repo.get_workspace_by_scope(session, scope=scope)
        if ws is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy không gian làm việc.",
                message_key="RESOURCE_NOT_FOUND",
            )
        await self._enforce_upload_limit(session, payload.max_file_size_mb)
        end_at = payload.end_at if payload.end_at is not None else payload.deadline
        campaign = Campaign(
            workspace_id=ws.id,
            title=payload.title,
            description=payload.description,
            status=payload.status,
            start_at=payload.start_at,
            deadline=payload.deadline,
            end_at=end_at,
            allow_late_submission=payload.allow_late_submission,
            allowed_mime_types=list(payload.allowed_mime_types),
            max_file_size_mb=payload.max_file_size_mb,
            max_files_per_submission=payload.max_files_per_submission,
            allow_resubmission=payload.allow_resubmission,
            max_resubmissions=payload.max_resubmissions if payload.allow_resubmission else 0,
            auto_scan=payload.auto_scan,
            require_ai_disclosure=payload.require_ai_disclosure,
            blind_grading=payload.blind_grading,
            ai_flag_threshold=payload.ai_flag_threshold,
            similarity_flag_threshold=payload.similarity_flag_threshold,
            similarity_exclude_quotes=payload.similarity_exclude_quotes,
            similarity_exclude_references=payload.similarity_exclude_references,
            similarity_author_visible=payload.similarity_author_visible,
            appeal_window_days=payload.appeal_window_days,
            color=payload.color,
            created_by=actor.id,
        )
        created = await self._repo.add_campaign(session, campaign)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="campaign.created",
                resource_type="campaign",
                resource_id=created.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"workspace_id": str(ws.id), "status": created.status},
            ),
        )
        emails = await self._build_schedule_notifications(
            session,
            scope=scope,
            actor=actor,
            campaign=created,
            workspace_name=ws.name,
            workspace_tz=ws.timezone,
        )
        return to_campaign_out(created), emails

    async def list_campaigns(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        status_filter: CampaignStatusLiteral | None,
        limit: int,
        offset: int,
    ) -> PaginatedCampaigns:
        """List campaigns filtered by role visibility and optional status."""
        visible = allowed_statuses_for_scope(scope)
        if status_filter is not None and status_filter not in visible:
            return PaginatedCampaigns(items=[], total=0, limit=limit, offset=offset)
        items, total = await self._repo.list_campaigns_scoped(
            session,
            scope=scope,
            allowed_statuses=visible,
            status_filter=status_filter,
            limit=limit,
            offset=offset,
        )
        return PaginatedCampaigns(
            items=[to_campaign_out(row) for row in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_campaign(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        campaign_id: uuid.UUID,
    ) -> CampaignOut:
        """Return single campaign if visible to caller role inside workspace."""
        visible = allowed_statuses_for_scope(scope)
        campaign = await self._repo.get_campaign_scoped(
            session,
            scope=scope,
            campaign_id=campaign_id,
            allowed_statuses=visible,
        )
        if campaign is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy đợt thu nhận.",
                message_key="RESOURCE_NOT_FOUND",
            )
        return to_campaign_out(campaign)

    async def update_campaign(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        campaign_id: uuid.UUID,
        payload: CampaignUpdateRequest,
        ctx: RequestContext,
    ) -> tuple[CampaignOut, list[OutgoingEmail]]:
        """Update campaign settings, transitions, or schedule with policy & threshold checks."""
        ws = await self._repo.get_workspace_by_scope(session, scope=scope)
        campaign = await self._repo.get_campaign_scoped(
            session, scope=scope, campaign_id=campaign_id
        )
        if ws is None or campaign is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy đợt thu nhận.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if campaign.status == "archived":
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="CAMPAIGN_ARCHIVED",
                message="Đợt thu nhận đã lưu trữ không thể chỉnh sửa.",
                message_key="CAMPAIGN_ARCHIVED",
            )

        self._validate_update_transition_and_dates(campaign, payload)
        if payload.max_file_size_mb is not None:
            await self._enforce_upload_limit(session, payload.max_file_size_mb)

        old_schedule = (campaign.start_at, campaign.deadline, campaign.end_at)
        old_status = campaign.status
        self._apply_campaign_patch(campaign, payload)
        new_schedule = (campaign.start_at, campaign.deadline, campaign.end_at)
        campaign.version += 1
        await self._repo.refresh_campaign(session, campaign)

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="campaign.updated",
                resource_type="campaign",
                resource_id=campaign.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "old_status": old_status,
                    "new_status": campaign.status,
                    "version": campaign.version,
                },
            ),
        )
        emails: list[OutgoingEmail] = []
        if new_schedule != old_schedule or (old_status == "draft" and campaign.status == "open"):
            emails = await self._build_schedule_notifications(
                session,
                scope=scope,
                actor=actor,
                campaign=campaign,
                workspace_name=ws.name,
                workspace_tz=ws.timezone,
            )
        return to_campaign_out(campaign), emails

    def _validate_update_transition_and_dates(
        self, campaign: Campaign, payload: CampaignUpdateRequest
    ) -> None:
        if payload.status is not None and payload.status != campaign.status:
            allowed = _ALLOWED_TRANSITIONS.get(campaign.status, frozenset())
            if payload.status not in allowed:
                raise AppError(
                    status_code=HTTPStatus.CONFLICT,
                    code="CAMPAIGN_INVALID_TRANSITION",
                    message="Chuyển đổi trạng thái đợt thu nhận không hợp lệ.",
                    message_key="CAMPAIGN_INVALID_TRANSITION",
                )
        next_start = payload.start_at if payload.start_at is not None else campaign.start_at
        next_deadline = payload.deadline if payload.deadline is not None else campaign.deadline
        next_end = payload.end_at if payload.end_at is not None else campaign.end_at
        if not (next_start <= next_deadline <= next_end):
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="CAMPAIGN_SCHEDULE_INVALID",
                message="Thời gian phải thỏa mãn start_at <= deadline <= end_at.",
                message_key="CAMPAIGN_SCHEDULE_INVALID",
            )

    def _apply_campaign_patch(self, campaign: Campaign, payload: CampaignUpdateRequest) -> None:
        fields = payload.model_dump(exclude_unset=True)
        for key, value in fields.items():
            setattr(campaign, key, value)
        if not campaign.allow_resubmission:
            campaign.max_resubmissions = 0

    async def patch_schedule(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        campaign_id: uuid.UUID,
        if_match: str | None,
        payload: SchedulePatchRequest,
        ctx: RequestContext,
    ) -> tuple[CampaignOut, list[OutgoingEmail]]:
        """Optimistically update campaign dates using weak/strong ETag (`If-Match`)."""
        expected_version = parse_campaign_etag(if_match, campaign_id)
        ws = await self._repo.get_workspace_by_scope(session, scope=scope)
        current = await self._repo.get_campaign_scoped(
            session, scope=scope, campaign_id=campaign_id
        )
        if ws is None or current is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy đợt thu nhận.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if current.status == "archived":
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="CAMPAIGN_ARCHIVED",
                message="Đợt thu nhận đã lưu trữ không thể thay đổi lịch.",
                message_key="CAMPAIGN_ARCHIVED",
            )

        before_dates = {
            "start_at": current.start_at.isoformat(),
            "deadline": current.deadline.isoformat(),
            "end_at": current.end_at.isoformat(),
            "version": current.version,
        }
        updated = await self._repo.atomic_update_schedule(
            session,
            scope=scope,
            campaign_id=campaign_id,
            expected_version=expected_version,
            start_at=payload.start_at,
            deadline=payload.deadline,
            end_at=payload.end_at,
        )
        if updated is None:
            conflict_err = await self._build_schedule_conflict(
                session,
                scope=scope,
                actor=actor,
                campaign_id=campaign_id,
                expected_version=expected_version,
                ctx=ctx,
            )
            raise conflict_err

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="campaign.schedule_updated",
                resource_type="campaign",
                resource_id=updated.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "before": before_dates,
                    "after": {
                        "start_at": updated.start_at.isoformat(),
                        "deadline": updated.deadline.isoformat(),
                        "end_at": updated.end_at.isoformat(),
                        "version": updated.version,
                    },
                },
            ),
        )
        emails = await self._build_schedule_notifications(
            session,
            scope=scope,
            actor=actor,
            campaign=updated,
            workspace_name=ws.name,
            workspace_tz=ws.timezone,
        )
        return to_campaign_out(updated), emails

    async def _build_schedule_conflict(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        actor: User,
        campaign_id: uuid.UUID,
        expected_version: int,
        ctx: RequestContext,
    ) -> AppError:
        latest = await self._repo.get_campaign_scoped(session, scope=scope, campaign_id=campaign_id)
        if latest is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy đợt thu nhận.",
                message_key="RESOURCE_NOT_FOUND",
            )
        latest_etag = format_campaign_etag(latest.id, latest.version)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type="campaign.schedule_conflict",
                resource_type="campaign",
                resource_id=latest.id,
                outcome="failure",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "expected_version": expected_version,
                    "current_version": latest.version,
                },
            ),
        )
        return AppError(
            status_code=HTTPStatus.CONFLICT,
            code="SCHEDULE_CONFLICT",
            message="Lịch đợt thu nhận vừa được người khác cập nhật.",
            message_key="SCHEDULE_CONFLICT",
            headers={"ETag": latest_etag},
            details=[
                ErrorDetail(field="etag", message=latest_etag),
                ErrorDetail(field="version", message=str(latest.version)),
                ErrorDetail(field="start_at", message=latest.start_at.isoformat()),
                ErrorDetail(field="deadline", message=latest.deadline.isoformat()),
                ErrorDetail(field="end_at", message=latest.end_at.isoformat()),
                ErrorDetail(field="status", message=latest.status),
                ErrorDetail(field="updated_at", message=latest.updated_at.isoformat()),
            ],
        )

    async def list_calendar_events(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        start_at: datetime | None,
        end_at: datetime | None,
        workspace_id_filter: uuid.UUID | None,
        timezone_name: str,
    ) -> CalendarEventsResponse:
        """Query calendar campaigns bounded to <= max range days & role visibility."""
        tz_valid = self._validate_tz_or_400(timezone_name)
        range_start, range_end = self._resolve_calendar_bounds(start_at, end_at)

        if workspace_id_filter is not None and scope.system_role != "admin":
            ws_scope = AccessScope(
                actor_id=scope.actor_id,
                system_role=scope.system_role,
                workspace_id=workspace_id_filter,
            )
            member = await self._access_repo.get_membership(session, scope=ws_scope)
            if member is None:
                raise AppError(
                    status_code=HTTPStatus.NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Không tìm thấy không gian làm việc.",
                    message_key="RESOURCE_NOT_FOUND",
                )

        rows = await self._repo.list_calendar_campaigns(
            session,
            scope=scope,
            start_utc=range_start,
            end_utc=range_end,
            workspace_id_filter=workspace_id_filter,
        )
        stats_map = await self._docs.get_stats_by_campaign_ids(
            session,
            scope=scope,
            campaign_ids=[campaign.id for campaign, _ws, _m in rows],
        )
        events: list[CalendarEventOut] = []
        for campaign, ws, member in rows:
            tot, sub, flg, rev = stats_map.get(campaign.id, (0, 0, 0, 0))
            events.append(
                CalendarEventOut(
                    id=campaign.id,
                    workspace_id=ws.id,
                    workspace_name=ws.name,
                    title=campaign.title,
                    status=campaign.status,
                    color=campaign.color,
                    start_at=campaign.start_at,
                    deadline=campaign.deadline,
                    end_at=campaign.end_at,
                    allow_late_submission=campaign.allow_late_submission,
                    version=campaign.version,
                    etag=format_campaign_etag(campaign.id, campaign.version),
                    can_edit_schedule=(
                        scope.system_role == "admin"
                        or (member is not None and member.role == "reviewer")
                    ),
                    stats=CampaignStatsSummary(
                        total_documents=tot,
                        submitted_count=sub,
                        flagged_count=flg,
                        reviewed_count=rev,
                    ),
                )
            )
        return CalendarEventsResponse(
            items=events,
            start=range_start,
            end=range_end,
            timezone=tz_valid,
            total=len(events),
        )

    def _validate_tz_or_400(self, timezone_name: str) -> str:
        try:
            return validate_iana_timezone(timezone_name)
        except ValueError as exc:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="INVALID_TIMEZONE",
                message="Múi giờ IANA không hợp lệ.",
                message_key="INVALID_TIMEZONE",
            ) from exc

    def _resolve_calendar_bounds(
        self, start_at: datetime | None, end_at: datetime | None
    ) -> tuple[datetime, datetime]:
        now = datetime.now(UTC)
        range_start = (
            start_at.astimezone(UTC)
            if start_at is not None and start_at.tzinfo is not None
            else (now - timedelta(days=30))
        )
        range_end = (
            end_at.astimezone(UTC)
            if end_at is not None and end_at.tzinfo is not None
            else (now + timedelta(days=60))
        )
        if start_at is not None and start_at.tzinfo is None:
            range_start = start_at.replace(tzinfo=UTC)
        if end_at is not None and end_at.tzinfo is None:
            range_end = end_at.replace(tzinfo=UTC)

        if range_end < range_start:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="CAMPAIGN_SCHEDULE_INVALID",
                message="Thời điểm kết thúc phải lớn hơn thời điểm bắt đầu.",
                message_key="CAMPAIGN_SCHEDULE_INVALID",
            )
        max_days = self._settings.calendar_max_range_days
        if (range_end - range_start) > timedelta(days=max_days):
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="CALENDAR_RANGE_TOO_WIDE",
                message=f"Phạm vi truy vấn lịch không được vượt quá {max_days} ngày.",
                message_key="CALENDAR_RANGE_TOO_WIDE",
            )
        return range_start, range_end

    async def export_calendar_ics(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        start_at: datetime | None,
        end_at: datetime | None,
        workspace_id_filter: uuid.UUID | None,
        timezone_name: str,
    ) -> bytes:
        """Export visible calendar campaigns as an RFC 5545 `.ics` file safely."""
        cal = await self.list_calendar_events(
            session,
            scope=scope,
            start_at=start_at,
            end_at=end_at,
            workspace_id_filter=workspace_id_filter,
            timezone_name=timezone_name,
        )
        tz = ZoneInfo(cal.timezone)
        lines: list[str] = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//AIDetector//Calendar//EN",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
        ]
        now_stamp = _format_ics_utc(datetime.now(UTC))
        for item in cal.items:
            summary = escape_ics_text(f"{item.workspace_name} - {item.title}")
            local_dl = item.deadline.astimezone(tz).strftime("%Y-%m-%d %H:%M %Z")
            desc = escape_ics_text(f"Status: {item.status} | Deadline: {local_dl}")
            ics_status = (
                "CANCELLED"
                if item.status == "archived"
                else ("TENTATIVE" if item.status == "draft" else "CONFIRMED")
            )
            lines.extend(
                [
                    "BEGIN:VEVENT",
                    f"UID:{item.id}@aidetector.local",
                    f"DTSTAMP:{now_stamp}",
                    f"DTSTART:{_format_ics_utc(item.start_at)}",
                    f"DTEND:{_format_ics_utc(item.end_at)}",
                    _fold_ics_line(f"SUMMARY:{summary}"),
                    _fold_ics_line(f"DESCRIPTION:{desc}"),
                    f"STATUS:{ics_status}",
                    "END:VEVENT",
                ]
            )
        lines.append("END:VCALENDAR")
        return ("\r\n".join(lines) + "\r\n").encode("utf-8")
