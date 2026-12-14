"""Owner-scoped analysis lifecycle service (create, list, get, delete, quotas, idempotency)."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import asc, delete, desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.rate_limit import AuthRateLimiter
from app.forensics.artifacts import StoredDerivedArtifact, sign_derived_artifacts
from app.forensics.base import DISCLAIMER_VI
from app.models.analysis import Analysis, AnalysisSignal
from app.models.file import FileRecord
from app.models.user import User
from app.schemas.analysis import (
    AnalysisListItem,
    AnalysisResult,
    AnalysisSortBy,
    AnalysisStatus,
    CreateAnalysisRequest,
    DerivedArtifactOut,
    PaginatedAnalyses,
    RemediationStepOut,
    SignalOut,
    SortOrder,
    SuspiciousSpanOut,
)
from app.schemas.audit import AuditEventCreate
from app.schemas.file import FileCategory
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.queue import JobQueueService
from app.services.report_pdf import build_analysis_report_pdf
from app.services.storage import StorageService

_NOT_FOUND_MSG = "Không tìm thấy tài nguyên."

_SORT_COLUMNS: dict[AnalysisSortBy, Any] = {  # SQLAlchemy ColumnElement union
    "created_at": Analysis.created_at,
    "ai_probability": Analysis.ai_probability,
    "manipulation_probability": Analysis.manipulation_probability,
}


_SIGNAL_DISPLAY_NAMES: dict[str, str] = {
    "img_ai_metadata_sig": "Chữ ký công cụ AI trong siêu dữ liệu",
    "img_c2pa": "Chứng thực nguồn gốc Content Credentials (C2PA)",
    "img_metadata_edit": "Dấu vết chỉnh sửa trong thông tin tệp (EXIF)",
    "img_ela": "Phân tích mức sai lệch nén ảnh (ELA)",
    "img_noise_inconsistency": "Độ đồng nhất nhiễu cảm biến theo vùng",
    "img_copy_move": "Phát hiện vùng nhân bản trong ảnh (Copy-Move)",
    "img_frequency_spectrum": "Phân tích phổ tần số hình ảnh (FFT)",
    "img_double_jpeg": "Dấu vết nén JPEG nhiều lần",
    "txt_burstiness": "Độ biến thiên độ dài câu (Burstiness)",
    "txt_lexical_diversity": "Độ đa dạng từ vựng (MTLD / Root-TTR)",
    "txt_structural_repetition": "Mức độ lặp cấu trúc & khung câu",
    "txt_template_markers": "Mật độ cụm từ nối khuôn mẫu",
    "txt_deepseek_judge": "Đánh giá phong cách văn bản bổ trợ (DeepSeek)",
    "doc_metadata_anomalies": "Bất thường siêu dữ liệu & lịch sử lưu tài liệu",
    "doc_tracked_changes": "Lịch sử theo dõi thay đổi & nhận xét (Tracked Changes)",
    "doc_style_inconsistency": "Độ đồng nhất phông chữ & định dạng",
    "doc_embedded_images": "Pháp y ảnh nhúng trong tài liệu",
}


def _decimal_to_float(val: object) -> float | None:
    if val is None:
        return None
    return float(str(val))


def _map_signal(row: AnalysisSignal) -> SignalOut:
    return SignalOut(
        signal_name=row.signal_name,
        display_name=_SIGNAL_DISPLAY_NAMES.get(row.signal_name, row.signal_name),
        target_axis=row.target_axis,
        value=_decimal_to_float(row.value),
        weight=float(row.weight),
        effective_weight=float(row.effective_weight),
        status=row.status,
        evidence=row.evidence,
        details=dict(row.details) if isinstance(row.details, dict) else {},
    )


class AnalysisService:
    """Manages user-owned analyses with strict owner_id isolation, quotas, and idempotency."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: StorageService,
        rate_limiter: AuthRateLimiter,
        audit: AuditService,
        queue: JobQueueService | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._rate_limiter = rate_limiter
        self._audit = audit
        self._queue = queue

    async def _enforce_rate_limit(
        self,
        *,
        namespace: str,
        user_id: uuid.UUID,
        limit: int,
        window_seconds: int,
    ) -> None:
        res = await self._rate_limiter.check_rate_limit(
            namespace=namespace,
            identifier=str(user_id),
            limit=limit,
            window_seconds=window_seconds,
        )
        if not res.allowed:
            raise AppError(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Quá nhiều yêu cầu phân tích, vui lòng thử lại sau.",
                headers={"Retry-After": str(res.retry_after_seconds)},
            )

    async def _enforce_daily_quota(self, session: AsyncSession, *, user_id: uuid.UUID) -> None:
        since = datetime.now(UTC) - timedelta(hours=24)
        stmt = select(func.count(Analysis.id)).where(
            Analysis.owner_id == user_id,
            Analysis.created_at >= since,
        )
        count = int((await session.execute(stmt)).scalar_one())
        if count >= self._settings.analyses_daily_limit:
            raise AppError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="QUOTA_EXCEEDED",
                message="Bạn đã đạt giới hạn số lần phân tích trong ngày.",
            )

    async def _find_active_analysis(
        self,
        session: AsyncSession,
        *,
        owner_id: uuid.UUID,
        file_id: uuid.UUID,
        algorithm_version: str,
    ) -> Analysis | None:
        stmt = select(Analysis).where(
            Analysis.owner_id == owner_id,
            Analysis.file_id == file_id,
            Analysis.algorithm_version == algorithm_version,
            Analysis.status.in_(("queued", "running", "done")),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    def _build_artifacts(
        self, *, owner_id: uuid.UUID, raw_artifacts: list[dict[str, object]]
    ) -> list[DerivedArtifactOut]:
        stored: list[StoredDerivedArtifact] = []
        for entry in raw_artifacts:
            try:
                stored.append(StoredDerivedArtifact.model_validate(entry))
            except Exception:  # noqa: S112 — skip malformed legacy artifact entry
                continue
        if not stored:
            return []
        return sign_derived_artifacts(
            storage=self._storage,
            owner_id=owner_id,
            artifacts=stored,
        )

    async def _serialize_analysis(
        self, session: AsyncSession, *, analysis: Analysis, owner_id: uuid.UUID
    ) -> AnalysisResult:
        sig_stmt = (
            select(AnalysisSignal)
            .where(
                AnalysisSignal.analysis_id == analysis.id,
                AnalysisSignal.owner_id == owner_id,
            )
            .order_by(AnalysisSignal.id.asc())
        )
        sig_rows = (await session.execute(sig_stmt)).scalars().all()
        remediation = [
            RemediationStepOut.model_validate(item)
            for item in (analysis.remediation or [])
            if isinstance(item, dict)
        ]
        spans = [
            SuspiciousSpanOut.model_validate(item)
            for item in (analysis.suspicious_spans or [])
            if isinstance(item, dict)
        ]
        artifacts = self._build_artifacts(
            owner_id=owner_id, raw_artifacts=analysis.derived_artifacts or []
        )
        return AnalysisResult(
            id=analysis.id,
            file_id=analysis.file_id,
            status=analysis.status,
            progress=int(analysis.progress),
            algorithm_version=analysis.algorithm_version,
            ai_probability=_decimal_to_float(analysis.ai_probability),
            manipulation_probability=_decimal_to_float(analysis.manipulation_probability),
            confidence=_decimal_to_float(analysis.confidence),
            verdict_level=analysis.verdict_level,
            disclaimer=DISCLAIMER_VI,
            signals=[_map_signal(row) for row in sig_rows],
            explanation=analysis.explanation,
            remediation=remediation,
            limitations=list(analysis.limitations or []),
            suspicious_spans=spans,
            artifacts=artifacts,
            error_code=analysis.error_code,
            created_at=analysis.created_at,
            completed_at=analysis.completed_at,
        )

    async def create_analysis(
        self,
        session: AsyncSession,
        *,
        user: User,
        payload: CreateAnalysisRequest,
    ) -> tuple[AnalysisResult, bool]:
        """Create or idempotently return an active analysis for an owned ready file."""
        await self._enforce_rate_limit(
            namespace="analyses_create",
            user_id=user.id,
            limit=self._settings.analyses_create_rate_limit,
            window_seconds=self._settings.analyses_create_window_seconds,
        )

        file_stmt = select(FileRecord).where(
            FileRecord.id == payload.file_id,
            FileRecord.owner_id == user.id,
        )
        file_rec = (await session.execute(file_stmt)).scalar_one_or_none()
        if file_rec is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        if file_rec.status != "ready":
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="FILE_NOT_READY",
                message="Tệp chưa ở trạng thái sẵn sàng để phân tích.",
            )

        algo = self._settings.algorithm_version
        existing = await self._find_active_analysis(
            session, owner_id=user.id, file_id=file_rec.id, algorithm_version=algo
        )
        if existing is not None:
            result = await self._serialize_analysis(session, analysis=existing, owner_id=user.id)
            return result, False

        await self._enforce_daily_quota(session, user_id=user.id)

        new_analysis = Analysis(
            owner_id=user.id,
            file_id=file_rec.id,
            algorithm_version=algo,
            content_sha256=file_rec.sha256,
            status="queued",
            progress=0,
        )
        created_new = False
        try:
            async with session.begin_nested():
                session.add(new_analysis)
                await session.flush()
            created_new = True
        except IntegrityError:
            # Concurrent POST /analyses raced on uq_analyses_file_algo: return the winner cleanly
            winner = await self._find_active_analysis(
                session, owner_id=user.id, file_id=file_rec.id, algorithm_version=algo
            )
            if winner is None:
                raise AppError(
                    status_code=status.HTTP_409_CONFLICT,
                    code="CONFLICT",
                    message="Yêu cầu phân tích đang xung đột, vui lòng thử lại.",
                ) from None
            result = await self._serialize_analysis(session, analysis=winner, owner_id=user.id)
            return result, False

        await session.commit()
        if created_new and self._queue is not None:
            await self._queue.enqueue_analysis(str(new_analysis.id))
        result = await self._serialize_analysis(session, analysis=new_analysis, owner_id=user.id)
        return result, True

    async def get_analysis(
        self, session: AsyncSession, *, user: User, analysis_id: uuid.UUID
    ) -> AnalysisResult:
        """Return a single owned analysis with fresh short-lived presigned artifact URLs."""
        await self._enforce_rate_limit(
            namespace="analyses_get",
            user_id=user.id,
            limit=self._settings.analyses_get_rate_limit,
            window_seconds=60,
        )
        stmt = select(Analysis).where(
            Analysis.id == analysis_id,
            Analysis.owner_id == user.id,
        )
        analysis = (await session.execute(stmt)).scalar_one_or_none()
        if analysis is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        return await self._serialize_analysis(session, analysis=analysis, owner_id=user.id)

    async def export_analysis_report(
        self,
        session: AsyncSession,
        *,
        user: User,
        analysis_id: uuid.UUID,
    ) -> tuple[bytes, str]:
        """Build a PDF report for an owned analysis and return its source filename."""
        result = await self.get_analysis(session, user=user, analysis_id=analysis_id)
        file_stmt = select(FileRecord).where(
            FileRecord.id == result.file_id,
            FileRecord.owner_id == user.id,
        )
        file_record = (await session.execute(file_stmt)).scalar_one_or_none()
        if file_record is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        return (
            build_analysis_report_pdf(analysis=result, filename=file_record.original_filename),
            file_record.original_filename,
        )

    async def list_analyses(
        self,
        session: AsyncSession,
        *,
        user: User,
        analysis_status: AnalysisStatus | None = None,
        file_category: FileCategory | None = None,
        sort_by: AnalysisSortBy = "created_at",
        sort_order: SortOrder = "desc",
        search: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        confidence_min: float | None = None,
        confidence_max: float | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedAnalyses:
        """List owner-scoped analyses with strict column-whitelisted sorting and filtering."""
        await self._enforce_rate_limit(
            namespace="analyses_list",
            user_id=user.id,
            limit=self._settings.analyses_list_rate_limit,
            window_seconds=60,
        )
        filters: list[Any] = [Analysis.owner_id == user.id, FileRecord.owner_id == user.id]
        if analysis_status is not None:
            filters.append(Analysis.status == analysis_status)
        if file_category is not None:
            filters.append(FileRecord.file_category == file_category)
        if search:
            escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            filters.append(FileRecord.original_filename.ilike(f"%{escaped}%", escape="\\"))
        if date_from is not None:
            filters.append(
                Analysis.created_at >= datetime.combine(date_from, time.min, tzinfo=UTC)
            )
        if date_to is not None:
            filters.append(
                Analysis.created_at <= datetime.combine(date_to, time.max, tzinfo=UTC)
            )
        if confidence_min is not None:
            filters.append(Analysis.confidence >= confidence_min)
        if confidence_max is not None:
            filters.append(Analysis.confidence <= confidence_max)

        count_stmt = (
            select(func.count(Analysis.id))
            .select_from(Analysis)
            .join(FileRecord, Analysis.file_id == FileRecord.id)
            .where(*filters)
        )
        total = int((await session.execute(count_stmt)).scalar_one())

        sort_col = _SORT_COLUMNS[sort_by]
        order_expr = (
            asc(sort_col).nullslast() if sort_order == "asc" else desc(sort_col).nullslast()
        )
        items_stmt = (
            select(Analysis, FileRecord.file_category, FileRecord.original_filename)
            .join(FileRecord, Analysis.file_id == FileRecord.id)
            .where(*filters)
            .order_by(order_expr, Analysis.id.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await session.execute(items_stmt)).all()
        items = [
            AnalysisListItem(
                id=analysis.id,
                file_id=analysis.file_id,
                file_category=cat,
                original_filename=fname,
                status=analysis.status,
                progress=int(analysis.progress),
                algorithm_version=analysis.algorithm_version,
                ai_probability=_decimal_to_float(analysis.ai_probability),
                manipulation_probability=_decimal_to_float(analysis.manipulation_probability),
                confidence=_decimal_to_float(analysis.confidence),
                verdict_level=analysis.verdict_level,
                error_code=analysis.error_code,
                created_at=analysis.created_at,
                completed_at=analysis.completed_at,
            )
            for analysis, cat, fname in rows
        ]
        return PaginatedAnalyses(items=items, total=total, limit=limit, offset=offset)

    async def delete_all_analyses(
        self,
        session: AsyncSession,
        *,
        user: User,
        ctx: RequestContext,
    ) -> None:
        """Delete all owned analyses and derived overlays without changing schema."""
        count_stmt = select(func.count(Analysis.id)).where(Analysis.owner_id == user.id)
        count = int((await session.execute(count_stmt)).scalar_one())
        if count == 0:
            return

        await self._storage.delete_prefix(f"users/{user.id}/derived/")
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="analysis.deleted_all",
                resource_type="analysis",
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"deleted_count": count},
            ),
        )
        await session.execute(delete(Analysis).where(Analysis.owner_id == user.id))
        await session.commit()

    async def delete_analysis(
        self,
        session: AsyncSession,
        *,
        user: User,
        analysis_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Delete an owned analysis, its derived RustFS overlays, signals & audit log."""
        stmt = (
            select(Analysis)
            .where(Analysis.id == analysis_id, Analysis.owner_id == user.id)
            .with_for_update()
        )
        analysis = (await session.execute(stmt)).scalar_one_or_none()
        if analysis is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )

        derived_prefix = f"users/{user.id}/derived/{analysis.id}/"
        await self._storage.delete_prefix(derived_prefix)
        for entry in analysis.derived_artifacts or []:
            key = entry.get("object_key") if isinstance(entry, dict) else None
            if isinstance(key, str) and key.startswith(derived_prefix):
                await self._storage.delete_object(key)

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="analysis.deleted",
                resource_type="analysis",
                resource_id=analysis.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
            ),
        )
        await session.delete(analysis)
        await session.commit()
