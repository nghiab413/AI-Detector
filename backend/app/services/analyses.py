"""Owner-scoped analysis lifecycle service (HTTP-agnostic, delegates SQL to repositories)."""

import uuid
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import cast

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.i18n import get_current_locale, normalize_locale
from app.core.rate_limit import AuthRateLimiter
from app.forensics.artifacts import StoredDerivedArtifact, sign_derived_artifacts
from app.forensics.base import get_disclaimer
from app.models.analysis import Analysis, AnalysisSignal
from app.models.user import User
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.file_repository import FileRepository
from app.schemas.analysis import (
    AnalysisListItem,
    AnalysisResult,
    AnalysisSortBy,
    AnalysisStatus,
    CreateAnalysisRequest,
    DerivedArtifactOut,
    PaginatedAnalyses,
    RemediationStepOut,
    SignalAxis,
    SignalOut,
    SignalStatus,
    SortOrder,
    SuspiciousSpanOut,
    VerdictLevel,
)
from app.schemas.audit import AuditEventCreate
from app.schemas.file import AiDisclosureLevel, FileCategory
from app.services.ai_disclosure import build_disclosure_comparison, evaluate_disclosure_alignment
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.false_positive_guard import evaluate_false_positive_guard
from app.services.queue import JobQueueService
from app.services.storage import StorageService

_NOT_FOUND_MSG = "Không tìm thấy tài nguyên."

_SIGNAL_DISPLAY_NAMES: dict[str, str] = {
    "img_ai_metadata_sig": "Chữ ký công cụ AI trong siêu dữ liệu",
    "img_c2pa": "Chứng thực nguồn gốc Content Credentials (C2PA)",
    "img_ela": "Mức lỗi nén phục vụ ước lượng AI (ELA)",
    "img_frequency_spectrum": "Phân tích phổ tần số hình ảnh (FFT)",
    "txt_burstiness": "Độ biến thiên độ dài câu (Burstiness)",
    "txt_lexical_diversity": "Độ đa dạng từ vựng (MTLD / Root-TTR)",
    "txt_structural_repetition": "Mức độ lặp cấu trúc & khung câu",
    "txt_template_markers": "Mật độ cụm từ nối khuôn mẫu",
    "txt_deepseek_judge": "Đánh giá phong cách văn bản bổ trợ (DeepSeek)",
    "doc_embedded_images": "Phân tích AI ảnh nhúng trong tài liệu",
}


_SIGNAL_DISPLAY_NAMES_EN: dict[str, str] = {
    "img_ai_metadata_sig": "AI Tool Signatures in Metadata",
    "img_c2pa": "Content Credentials Authenticity (C2PA)",
    "img_ela": "Error Level Analysis for AI Evidence (ELA)",
    "img_frequency_spectrum": "Image Frequency Spectrum Analysis (FFT)",
    "txt_burstiness": "Sentence Length Variation (Burstiness)",
    "txt_lexical_diversity": "Lexical Diversity (MTLD / Root-TTR)",
    "txt_structural_repetition": "Structural & Frame Repetition",
    "txt_template_markers": "Template Transition Marker Density",
    "txt_deepseek_judge": "Auxiliary Writing-Style Evaluation (DeepSeek)",
    "doc_embedded_images": "AI Analysis of Embedded Document Images",
}


def get_signal_display_name(signal_name: str, locale: str | None = None) -> str:
    """Return localized display label for a detection signal."""
    lang = normalize_locale(locale or get_current_locale())
    mapping = _SIGNAL_DISPLAY_NAMES_EN if lang == "en" else _SIGNAL_DISPLAY_NAMES
    return mapping.get(signal_name, signal_name)


def _decimal_to_float(val: object) -> float | None:
    if val is None:
        return None
    return float(str(val))


def _map_signal(row: AnalysisSignal, *, locale: str | None = None) -> SignalOut:
    return SignalOut(
        signal_name=row.signal_name,
        display_name=get_signal_display_name(row.signal_name, locale=locale),
        target_axis=cast(SignalAxis, row.target_axis),
        value=_decimal_to_float(row.value),
        weight=float(row.weight),
        effective_weight=float(row.effective_weight),
        status=cast(SignalStatus, row.status),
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
        analysis_repo: AnalysisRepository | None = None,
        file_repo: FileRepository | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._rate_limiter = rate_limiter
        self._audit = audit
        self._queue = queue
        self._analyses = analysis_repo or AnalysisRepository()
        self._files = file_repo or FileRepository()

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
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Quá nhiều yêu cầu phân tích, vui lòng thử lại sau.",
                headers={"Retry-After": str(res.retry_after_seconds)},
            )

    async def _enforce_daily_quota(self, session: AsyncSession, *, user_id: uuid.UUID) -> None:
        since = datetime.now(UTC) - timedelta(hours=24)
        count = await self._analyses.count_since(session, owner_id=user_id, since=since)
        if count >= self._settings.analyses_daily_limit:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="QUOTA_EXCEEDED",
                message="Bạn đã đạt giới hạn số lần phân tích trong ngày.",
            )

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
        locale = get_current_locale()
        sig_rows = await self._analyses.list_signals_scoped(
            session, analysis_id=analysis.id, owner_id=owner_id
        )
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
        file_rec = await self._files.get_by_id_scoped(
            session, file_id=analysis.file_id, owner_id=owner_id
        )
        ai_prob = _decimal_to_float(analysis.ai_probability)
        conf = _decimal_to_float(analysis.confidence)
        ai_disclosure = build_disclosure_comparison(
            level=file_rec.ai_disclosure_level if file_rec is not None else None,
            tools=file_rec.ai_disclosure_tools if file_rec is not None else None,
            note=file_rec.ai_disclosure_note if file_rec is not None else None,
            disclosed_at=file_rec.ai_disclosed_at if file_rec is not None else None,
            ai_probability=ai_prob,
            confidence=conf,
        )
        mapped_signals = [_map_signal(row, locale=locale) for row in sig_rows]
        fp_guard = (
            evaluate_false_positive_guard(
                file_category=cast(FileCategory, file_rec.file_category)
                if file_rec is not None
                else None,
                ai_probability=ai_prob,
                confidence=conf,
                signals=mapped_signals,
                extracted_meta=file_rec.extracted_meta if file_rec is not None else None,
            )
            if analysis.status == "done"
            else None
        )
        return AnalysisResult(
            id=analysis.id,
            file_id=analysis.file_id,
            status=cast(AnalysisStatus, analysis.status),
            progress=int(analysis.progress),
            algorithm_version=analysis.algorithm_version,
            ai_probability=ai_prob,
            confidence=conf,
            verdict_level=cast(VerdictLevel | None, analysis.verdict_level),
            disclaimer=get_disclaimer(locale),
            signals=mapped_signals,
            explanation=analysis.explanation,
            remediation=remediation,
            limitations=list(analysis.limitations or []),
            suspicious_spans=spans,
            artifacts=artifacts,
            ai_disclosure=ai_disclosure,
            false_positive_guard=fp_guard,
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

        file_rec = await self._files.get_by_id_scoped(
            session, file_id=payload.file_id, owner_id=user.id
        )
        if file_rec is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        if file_rec.status != "ready":
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="FILE_NOT_READY",
                message="Tệp chưa ở trạng thái sẵn sàng để phân tích.",
            )

        algo = self._settings.algorithm_version
        existing = await self._analyses.find_active_for_file(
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
        try:
            async with session.begin_nested():
                await self._analyses.add(session, new_analysis)
        except IntegrityError:
            winner = await self._analyses.find_active_for_file(
                session, owner_id=user.id, file_id=file_rec.id, algorithm_version=algo
            )
            if winner is None:
                raise AppError(
                    status_code=HTTPStatus.CONFLICT,
                    code="CONFLICT",
                    message="Yêu cầu phân tích đang xung đột, vui lòng thử lại.",
                ) from None
            result = await self._serialize_analysis(session, analysis=winner, owner_id=user.id)
            return result, False

        result = await self._serialize_analysis(session, analysis=new_analysis, owner_id=user.id)
        return result, True

    async def enqueue_analysis(
        self, analysis_id: uuid.UUID, *, output_language: str | None = None
    ) -> None:
        """Enqueue analysis job on `analysis` queue after caller transaction commits."""
        if self._queue is not None:
            lang = normalize_locale(output_language or get_current_locale())
            await self._queue.enqueue_analysis(str(analysis_id), output_language=lang)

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
        analysis = await self._analyses.get_by_id_scoped(
            session, analysis_id=analysis_id, owner_id=user.id
        )
        if analysis is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        return await self._serialize_analysis(session, analysis=analysis, owner_id=user.id)

    async def list_analyses(
        self,
        session: AsyncSession,
        *,
        user: User,
        analysis_status: AnalysisStatus | None = None,
        file_category: FileCategory | None = None,
        sort_by: AnalysisSortBy = "created_at",
        sort_order: SortOrder = "desc",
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
        rows, total = await self._analyses.list_scoped(
            session,
            owner_id=user.id,
            analysis_status=analysis_status,
            file_category=file_category,
            sort_by=sort_by,
            sort_order=sort_order,
            limit=limit,
            offset=offset,
        )
        items: list[AnalysisListItem] = []
        for analysis, cat, fname, disc_level in rows:
            ai_prob = _decimal_to_float(analysis.ai_probability)
            conf = _decimal_to_float(analysis.confidence)
            typed_level = cast(AiDisclosureLevel | None, disc_level)
            items.append(
                AnalysisListItem(
                    id=analysis.id,
                    file_id=analysis.file_id,
                    file_category=cast(FileCategory, cat),
                    original_filename=fname,
                    status=cast(AnalysisStatus, analysis.status),
                    progress=int(analysis.progress),
                    algorithm_version=analysis.algorithm_version,
                    ai_probability=ai_prob,
                    confidence=conf,
                    verdict_level=cast(VerdictLevel | None, analysis.verdict_level),
                    ai_disclosure_level=typed_level,
                    disclosure_alignment=evaluate_disclosure_alignment(
                        level=typed_level,
                        ai_probability=ai_prob,
                        confidence=conf,
                    ),
                    error_code=analysis.error_code,
                    created_at=analysis.created_at,
                    completed_at=analysis.completed_at,
                )
            )
        return PaginatedAnalyses(items=items, total=total, limit=limit, offset=offset)

    async def delete_analysis(
        self,
        session: AsyncSession,
        *,
        user: User,
        analysis_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Delete an owned analysis, its derived RustFS overlays, signals & audit log."""
        analysis = await self._analyses.get_by_id_scoped(
            session, analysis_id=analysis_id, owner_id=user.id, for_update=True
        )
        if analysis is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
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
        await self._analyses.delete(session, analysis)
