"""Analysis lifecycle, EXIF redaction, Re-run, Revision Advisor & Compare v2 service."""

import difflib
import uuid
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Literal, cast

from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.i18n import get_current_locale, normalize_locale
from app.core.policy import (
    AccessScope,
    ActorContext,
    Permission,
    ResourceContext,
    SystemRole,
    authorize,
)
from app.core.rate_limit import AuthRateLimiter
from app.forensics.artifacts import StoredDerivedArtifact, sign_derived_artifacts
from app.forensics.base import get_disclaimer
from app.forensics.metadata import redact_exif_tree
from app.models.analysis import Analysis, AnalysisSignal
from app.models.campaign import Campaign
from app.models.document import Document, DocumentVersion
from app.models.user import User
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.file_repository import FileRepository
from app.repositories.job_repository import JobRepository
from app.repositories.similarity_repository import SimilarityRepository
from app.schemas.analysis import (
    AnalysisListItem,
    AnalysisResult,
    AnalysisSortBy,
    AnalysisStatus,
    CampaignBatchRerunOut,
    CreateAnalysisRequest,
    DerivedArtifactOut,
    DiffLineOut,
    DocumentCompareOut,
    ExifTreeOut,
    PaginatedAnalyses,
    RemediationStepOut,
    RerunAnalysisOut,
    RerunAnalysisRequest,
    RevisionSuggestionListOut,
    RevisionSuggestionOut,
    SignalAxis,
    SignalDiffItem,
    SignalOut,
    SignalStatus,
    SortOrder,
    SuspiciousSpanOut,
    VerdictLevel,
    VersionAnalysisHistoryOut,
    VersionCompareSummary,
)
from app.schemas.audit import AuditEventCreate
from app.schemas.file import AiDisclosureLevel, FileCategory
from app.services.ai_disclosure import build_disclosure_comparison, evaluate_disclosure_alignment
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.false_positive_guard import evaluate_false_positive_guard
from app.services.jobs import JobService, StagedDispatch
from app.services.queue import JobQueueService
from app.services.revision_advisor import get_ethical_notice
from app.services.storage import StorageService
from app.services.workspace_access import WorkspaceAccessService

_NOT_FOUND_MSG = "Không tìm thấy tài nguyên."
_MAX_DIFF_LINES = 400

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
    "doc_metadata_ai": "Siêu dữ liệu phần mềm tạo tài liệu",
    "doc_structure_ai": "Cấu trúc phân đoạn & trích dẫn văn bản",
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
    "doc_metadata_ai": "Document Generator Metadata Clues",
    "doc_structure_ai": "Document Paragraph & Citation Structure",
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
        details=dict(row.details or {}),
    )


def _extract_span_labels(spans_raw: list[dict[str, object]] | None) -> list[str]:
    labels: list[str] = []
    seen: set[str] = set()
    for entry in spans_raw or []:
        if not isinstance(entry, dict):
            continue
        raw = entry.get("quote") or entry.get("reason")
        if not isinstance(raw, str):
            continue
        cleaned = " ".join(raw.split())[:220]
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            labels.append(cleaned)
    return labels


def _compute_diff_lines(text_v1: str, text_v2: str) -> list[DiffLineOut]:
    lines_v1 = text_v1.splitlines()
    lines_v2 = text_v2.splitlines()
    if not lines_v1 and not lines_v2:
        return []
    matcher = difflib.SequenceMatcher(None, lines_v1, lines_v2)
    out: list[DiffLineOut] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for ln in lines_v1[i1:i2]:
                out.append(DiffLineOut(kind="equal", text=ln))
        elif tag in ("replace", "delete"):
            for ln in lines_v1[i1:i2]:
                out.append(DiffLineOut(kind="remove", text=ln))
            if tag == "replace":
                for ln in lines_v2[j1:j2]:
                    out.append(DiffLineOut(kind="add", text=ln))
        elif tag == "insert":
            for ln in lines_v2[j1:j2]:
                out.append(DiffLineOut(kind="add", text=ln))
        if len(out) >= _MAX_DIFF_LINES:
            return out[:_MAX_DIFF_LINES]
    return out


class AnalysisService:
    """Business logic for File v1 & DocumentVersion v2 AI analyses, re-runs, advisor & compare."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: StorageService,
        rate_limiter: AuthRateLimiter,
        audit: AuditService,
        queue: JobQueueService | None = None,
        redis: Redis | None = None,
        analysis_repo: AnalysisRepository | None = None,
        file_repo: FileRepository | None = None,
        access_service: WorkspaceAccessService | None = None,
        job_repo: JobRepository | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._rate_limiter = rate_limiter
        self._audit = audit
        self._queue = queue
        self._jobs = JobService(settings=settings, queue=queue, redis=redis, audit=audit)
        self._pending_tickets: dict[str, StagedDispatch] = {}
        self._analyses = analysis_repo or AnalysisRepository()
        self._files = file_repo or FileRepository()
        self._access = access_service or WorkspaceAccessService()
        self._job_repo = job_repo or JobRepository()

    def _stage_ticket(self, ticket: StagedDispatch | None) -> None:
        if ticket is not None:
            self._pending_tickets[str(ticket.job.id)] = ticket

    async def dispatch_pending_tickets(self) -> None:
        """Push staged jobs to arq and Redis SSE strictly after DB commit."""
        tickets = list(self._pending_tickets.values())
        self._pending_tickets.clear()
        for ticket in tickets:
            await self._jobs.dispatch_ticket(ticket)

    async def _enforce_rate_limit(
        self, *, namespace: str, user_id: uuid.UUID, limit: int, window_seconds: int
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

    async def _authorize_analysis_access(
        self,
        session: AsyncSession,
        *,
        user: User,
        analysis: Analysis,
        doc: Document | None,
        permission: Permission,
        ctx: RequestContext | None,
    ) -> tuple[bool, AccessScope]:
        """Enforce 404/403 RBAC & admin-read audit; return `(include_sensitive_exif, scope)`."""
        if analysis.workspace_id is None:
            if analysis.owner_id == user.id:
                sys_role: SystemRole = "admin" if user.system_role == "admin" else "user"
                scope = AccessScope(actor_id=user.id, system_role=sys_role, owner_only=True)
                return True, scope
            if user.system_role == "admin":
                await self._audit.record(
                    session,
                    AuditEventCreate(
                        actor_user_id=user.id,
                        event_type="admin.read_submission_content",
                        resource_type="analysis",
                        resource_id=analysis.id,
                        outcome="success",
                        request_id=ctx.request_id if ctx else None,
                        ip_address=ctx.ip_address if ctx else None,
                    ),
                )
                return True, AccessScope(actor_id=user.id, system_role="admin", owner_only=False)
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )

        actor = await self._access.resolve_actor_context(
            session, user=user, workspace_id=analysis.workspace_id
        )
        decision = authorize(
            actor,
            permission,
            ResourceContext(
                workspace_id=analysis.workspace_id,
                owner_id=analysis.owner_id,
                is_final=doc.is_final if doc is not None else False,
                is_submission_content=True,
                is_public_in_workspace=False,
            ),
        )
        if decision.audit_required:
            await self._audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=user.id,
                    event_type=decision.audit_action or "admin.read_submission_content",
                    resource_type="analysis",
                    resource_id=analysis.id,
                    outcome="success",
                    request_id=ctx.request_id if ctx else None,
                    ip_address=ctx.ip_address if ctx else None,
                    metadata={
                        "workspace_id": str(analysis.workspace_id),
                        "document_id": str(doc.id) if doc is not None else None,
                    },
                ),
            )
        include_sensitive = actor.workspace_role == "reviewer" or actor.system_role == "admin"
        return include_sensitive, decision.scope

    async def _authorize_document_access(
        self,
        session: AsyncSession,
        *,
        user: User,
        document_id: uuid.UUID,
        permission: Permission,
        ctx: RequestContext | None,
    ) -> tuple[Document, Campaign | None, ActorContext, AccessScope, bool]:
        pair = await self._analyses.get_document_with_campaign_system(
            session, document_id=document_id
        )
        if pair is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        doc, campaign = pair
        actor = await self._access.resolve_actor_context(
            session, user=user, workspace_id=doc.workspace_id
        )
        decision = authorize(
            actor,
            permission,
            ResourceContext(
                workspace_id=doc.workspace_id,
                owner_id=doc.owner_id,
                is_final=doc.is_final,
                is_submission_content=True,
                is_public_in_workspace=False,
            ),
        )
        if decision.audit_required:
            await self._audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=user.id,
                    event_type=decision.audit_action or "admin.read_submission_content",
                    resource_type="document",
                    resource_id=doc.id,
                    outcome="success",
                    request_id=ctx.request_id if ctx else None,
                    ip_address=ctx.ip_address if ctx else None,
                    metadata={"workspace_id": str(doc.workspace_id)},
                ),
            )
        include_sensitive = actor.workspace_role == "reviewer" or actor.system_role == "admin"
        return doc, campaign, actor, decision.scope, include_sensitive

    async def _serialize_analysis(
        self,
        session: AsyncSession,
        *,
        analysis: Analysis,
        owner_id: uuid.UUID,
        include_sensitive_exif: bool = True,
        doc: Document | None = None,
        ver: DocumentVersion | None = None,
        campaign: Campaign | None = None,
    ) -> AnalysisResult:
        locale = get_current_locale()
        sig_rows = await self._analyses.list_signals_for_analysis_checked(
            session, analysis_id=analysis.id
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
        file_rec = (
            await self._files.get_by_id_scoped(session, file_id=analysis.file_id, owner_id=owner_id)
            if analysis.file_id is not None
            else None
        )
        ai_prob = _decimal_to_float(analysis.ai_probability)
        conf = _decimal_to_float(analysis.confidence)
        disc_source = ver if ver is not None else file_rec
        ai_disclosure = build_disclosure_comparison(
            level=disc_source.ai_disclosure_level if disc_source is not None else None,
            tools=disc_source.ai_disclosure_tools if disc_source is not None else None,
            note=disc_source.ai_disclosure_note if disc_source is not None else None,
            disclosed_at=disc_source.ai_disclosed_at if disc_source is not None else None,
            ai_probability=ai_prob,
            confidence=conf,
        )
        mapped_signals = [_map_signal(row, locale=locale) for row in sig_rows]
        fp_category: FileCategory | None = None
        if file_rec is not None:
            fp_category = cast(FileCategory, file_rec.file_category)
        elif ver is not None:
            if ver.media_kind == "image":
                fp_category = "image"
            elif ver.mime_type == "application/pdf":
                fp_category = "pdf"
            else:
                fp_category = "docx"
        fp_extracted_meta = (
            file_rec.extracted_meta
            if file_rec is not None
            else (
                dict(analysis.extracted_doc_meta_json) if analysis.extracted_doc_meta_json else None
            )
        )
        fp_guard = (
            evaluate_false_positive_guard(
                file_category=fp_category,
                ai_probability=ai_prob,
                confidence=conf,
                signals=mapped_signals,
                extracted_meta=fp_extracted_meta,
            )
            if analysis.status == "done"
            else None
        )
        exif_tree_out: ExifTreeOut | None = None
        if analysis.exif_tree_json:
            redacted_dict = redact_exif_tree(
                dict(analysis.exif_tree_json), include_sensitive=include_sensitive_exif
            )
            exif_tree_out = ExifTreeOut.model_validate(redacted_dict)
        return AnalysisResult(
            id=analysis.id,
            file_id=analysis.file_id,
            document_id=doc.id if doc is not None else (ver.document_id if ver else None),
            document_version_id=analysis.document_version_id,
            workspace_id=analysis.workspace_id,
            campaign_id=campaign.id if campaign is not None else (doc.campaign_id if doc else None),
            campaign_title=campaign.title if campaign is not None else None,
            ai_flag_threshold=float(campaign.ai_flag_threshold) if campaign is not None else None,
            media_kind=cast(
                Literal["image", "document"] | None,
                ver.media_kind if ver is not None else None,
            ),
            original_filename=ver.original_filename if ver is not None else None,
            run_no=int(analysis.run_no),
            status=cast(AnalysisStatus, analysis.status),
            progress=int(analysis.progress),
            algorithm_version=analysis.algorithm_version,
            model_used=analysis.model_used,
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
            exif_tree=exif_tree_out,
            extracted_doc_meta=dict(analysis.extracted_doc_meta_json or {}),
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
        """Enqueue File v1 analysis job on `analysis` queue after caller transaction commits."""
        if self._queue is not None:
            lang = normalize_locale(output_language or get_current_locale())
            await self._queue.enqueue_analysis(str(analysis_id), output_language=lang)

    async def get_analysis(
        self,
        session: AsyncSession,
        *,
        user: User,
        analysis_id: uuid.UUID,
        ctx: RequestContext | None = None,
    ) -> AnalysisResult:
        """Return analysis details enforcing RBAC/IDOR + EXIF sensitive redaction."""
        await self._enforce_rate_limit(
            namespace="analyses_get",
            user_id=user.id,
            limit=self._settings.analyses_get_rate_limit,
            window_seconds=60,
        )
        context_row = await self._analyses.get_analysis_context_system(
            session, analysis_id=analysis_id
        )
        if context_row is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        analysis, doc, ver, campaign = context_row
        include_sensitive, _ = await self._authorize_analysis_access(
            session,
            user=user,
            analysis=analysis,
            doc=doc,
            permission=Permission.ANALYSIS_READ,
            ctx=ctx,
        )
        return await self._serialize_analysis(
            session,
            analysis=analysis,
            owner_id=analysis.owner_id,
            include_sensitive_exif=include_sensitive,
            doc=doc,
            ver=ver,
            campaign=campaign,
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
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedAnalyses:
        """List owner-scoped analyses across File v1 & DocumentVersion v2."""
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
        for analysis, cat, fname, doc_id, disc_level in rows:
            ai_prob = _decimal_to_float(analysis.ai_probability)
            conf = _decimal_to_float(analysis.confidence)
            typed_level = cast(AiDisclosureLevel | None, disc_level)
            items.append(
                AnalysisListItem(
                    id=analysis.id,
                    file_id=analysis.file_id,
                    document_id=doc_id,
                    document_version_id=analysis.document_version_id,
                    run_no=int(analysis.run_no),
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

    async def list_version_analyses(
        self,
        session: AsyncSession,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        ctx: RequestContext | None = None,
    ) -> VersionAnalysisHistoryOut:
        """Return ordered analysis runs (`run_no` desc) for a DocumentVersion."""
        doc, campaign, _actor, scope, include_sensitive = await self._authorize_document_access(
            session,
            user=user,
            document_id=document_id,
            permission=Permission.ANALYSIS_READ,
            ctx=ctx,
        )
        ver = await self._analyses.get_version_for_document_system(
            session, document_id=document_id, version_id=version_id
        )
        if ver is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        runs = await self._analyses.list_for_version_scoped(
            session, scope=scope, document_id=document_id, version_id=version_id
        )
        serialized = [
            await self._serialize_analysis(
                session,
                analysis=item,
                owner_id=doc.owner_id,
                include_sensitive_exif=include_sensitive,
                doc=doc,
                ver=ver,
                campaign=campaign,
            )
            for item in runs
        ]
        return VersionAnalysisHistoryOut(
            document_id=document_id,
            document_version_id=version_id,
            items=serialized,
            total=len(serialized),
        )

    async def _stage_version_rerun(
        self,
        session: AsyncSession,
        *,
        actor: User,
        doc: Document,
        ver: DocumentVersion,
        output_language: str,
        audit_action: str,
        ctx: RequestContext | None,
    ) -> RerunAnalysisOut:
        if ver.upload_status != "validated":
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="FILE_NOT_READY",
                message="Phiên bản tài liệu chưa hoàn tất kiểm chứng tệp.",
                message_key="FILE_NOT_READY",
            )

        existing = await self._analyses.find_active_for_version(session, version_id=ver.id)
        if existing is not None:
            active_job = await self._job_repo.find_active_scan_job_for_version_system(
                session, version_id=ver.id
            )
            if active_job is None:
                raise AppError(
                    status_code=HTTPStatus.CONFLICT,
                    code="ANALYSIS_ALREADY_RUNNING",
                    message="Phiên bản này đang có lượt phân tích chưa hoàn tất.",
                    message_key="ANALYSIS_ALREADY_RUNNING",
                )
            return RerunAnalysisOut(
                analysis_id=existing.id,
                job_id=active_job.id,
                run_no=int(existing.run_no),
                status=cast(AnalysisStatus, existing.status),
                document_id=doc.id,
                document_version_id=ver.id,
            )

        next_run = await self._analyses.next_run_no_for_version(session, version_id=ver.id)
        new_analysis = Analysis(
            owner_id=doc.owner_id,
            workspace_id=doc.workspace_id,
            document_version_id=ver.id,
            file_id=None,
            run_no=next_run,
            algorithm_version=self._settings.algorithm_version,
            content_sha256=ver.sha256,
            status="queued",
            progress=0,
        )
        try:
            async with session.begin_nested():
                await self._analyses.add(session, new_analysis)
        except IntegrityError:
            winner = await self._analyses.find_active_for_version(session, version_id=ver.id)
            active_job = await self._job_repo.find_active_scan_job_for_version_system(
                session, version_id=ver.id
            )
            if winner is not None and active_job is not None:
                return RerunAnalysisOut(
                    analysis_id=winner.id,
                    job_id=active_job.id,
                    run_no=int(winner.run_no),
                    status=cast(AnalysisStatus, winner.status),
                    document_id=doc.id,
                    document_version_id=ver.id,
                )
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="ANALYSIS_ALREADY_RUNNING",
                message="Phiên bản này đang có lượt phân tích chưa hoàn tất.",
                message_key="ANALYSIS_ALREADY_RUNNING",
            ) from None

        job_out, ticket = await self._jobs.stage_job(
            session,
            queue_name="analysis",
            job_type="rescan",
            workspace_id=doc.workspace_id,
            created_by=actor.id,
            resource_type="document_version",
            resource_id=ver.id,
            arq_func="scan_document_version_job",
            idempotency_key=f"rescan:{ver.id}:run:{next_run}",
            payload_json={
                "document_id": str(doc.id),
                "version_id": str(ver.id),
                "analysis_id": str(new_analysis.id),
                "run_no": next_run,
                "output_language": output_language,
            },
        )
        doc.submission_status = "scanning"
        self._stage_ticket(ticket)

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor.id,
                event_type=audit_action,
                resource_type="analysis",
                resource_id=new_analysis.id,
                outcome="success",
                request_id=ctx.request_id if ctx else None,
                ip_address=ctx.ip_address if ctx else None,
                metadata={
                    "document_id": str(doc.id),
                    "version_id": str(ver.id),
                    "run_no": next_run,
                    "job_id": str(job_out.id),
                },
            ),
        )
        return RerunAnalysisOut(
            analysis_id=new_analysis.id,
            job_id=job_out.id,
            run_no=next_run,
            status="queued",
            document_id=doc.id,
            document_version_id=ver.id,
        )

    async def rerun_version_analysis(
        self,
        session: AsyncSession,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        payload: RerunAnalysisRequest | None = None,
        ctx: RequestContext | None = None,
    ) -> RerunAnalysisOut:
        """Create non-overwriting `run_no + 1` AI analysis & enqueue onto `analysis` queue."""
        await self._enforce_rate_limit(
            namespace="analyses_rerun",
            user_id=user.id,
            limit=self._settings.analyses_rerun_rate_limit,
            window_seconds=self._settings.analyses_rerun_window_seconds,
        )
        doc, _campaign, _actor, _scope, _inc = await self._authorize_document_access(
            session,
            user=user,
            document_id=document_id,
            permission=Permission.ANALYSIS_RERUN,
            ctx=ctx,
        )
        ver = await self._analyses.get_version_for_document_system(
            session, document_id=document_id, version_id=version_id
        )
        if ver is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        lang = normalize_locale(
            (payload.output_language if payload else None) or get_current_locale()
        )
        return await self._stage_version_rerun(
            session,
            actor=user,
            doc=doc,
            ver=ver,
            output_language=lang,
            audit_action="analysis.rerun_requested",
            ctx=ctx,
        )

    async def rerun_by_analysis_id(
        self,
        session: AsyncSession,
        *,
        user: User,
        analysis_id: uuid.UUID,
        payload: RerunAnalysisRequest | None = None,
        ctx: RequestContext | None = None,
    ) -> RerunAnalysisOut:
        """Trigger a new `run_no` re-run from an existing DocumentVersion analysis ID."""
        await self._enforce_rate_limit(
            namespace="analyses_rerun",
            user_id=user.id,
            limit=self._settings.analyses_rerun_rate_limit,
            window_seconds=self._settings.analyses_rerun_window_seconds,
        )
        context_row = await self._analyses.get_analysis_context_system(
            session, analysis_id=analysis_id
        )
        if context_row is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        analysis, doc, ver, _campaign = context_row
        await self._authorize_analysis_access(
            session,
            user=user,
            analysis=analysis,
            doc=doc,
            permission=Permission.ANALYSIS_RERUN,
            ctx=ctx,
        )
        if doc is None or ver is None:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="ANALYSIS_VERSION_REQUIRED",
                message="Chỉ hỗ trợ chạy lại theo phiên bản tài liệu workspace v2.",
            )
        lang = normalize_locale(
            (payload.output_language if payload else None) or get_current_locale()
        )
        return await self._stage_version_rerun(
            session,
            actor=user,
            doc=doc,
            ver=ver,
            output_language=lang,
            audit_action="analysis.rerun_requested",
            ctx=ctx,
        )

    async def rerun_campaign_analyses(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        user: User,
        campaign_id: uuid.UUID,
        payload: RerunAnalysisRequest | None = None,
        ctx: RequestContext | None = None,
    ) -> CampaignBatchRerunOut:
        """Batch re-run validated non-final submissions in a campaign (reviewer-only, throttled)."""
        await self._enforce_rate_limit(
            namespace="campaign_batch_rerun",
            user_id=user.id,
            limit=self._settings.analyses_rerun_rate_limit,
            window_seconds=self._settings.analyses_rerun_window_seconds,
        )
        campaign = await self._analyses.get_campaign_scoped(
            session, scope=scope, campaign_id=campaign_id
        )
        if campaign is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        max_docs = self._settings.campaign_batch_rerun_max_docs
        pairs = await self._analyses.list_campaign_rerunnable_docs_scoped(
            session, scope=scope, campaign_id=campaign_id, limit=max_docs * 3
        )
        lang = normalize_locale(
            (payload.output_language if payload else None) or get_current_locale()
        )
        job_ids: list[uuid.UUID] = []
        skipped_count = 0

        for doc, ver in pairs:
            if doc.is_final or ver is None or ver.upload_status != "validated":
                skipped_count += 1
                continue
            if len(job_ids) >= max_docs:
                skipped_count += 1
                continue
            existing = await self._analyses.find_active_for_version(session, version_id=ver.id)
            if existing is not None:
                skipped_count += 1
                continue
            res = await self._stage_version_rerun(
                session,
                actor=user,
                doc=doc,
                ver=ver,
                output_language=lang,
                audit_action="campaign.batch_rerun_item",
                ctx=ctx,
            )
            job_ids.append(res.job_id)

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="campaign.batch_rerun_triggered",
                resource_type="campaign",
                resource_id=campaign.id,
                outcome="success",
                request_id=ctx.request_id if ctx else None,
                ip_address=ctx.ip_address if ctx else None,
                metadata={"queued_count": len(job_ids), "skipped_count": skipped_count},
            ),
        )
        return CampaignBatchRerunOut(
            campaign_id=campaign.id,
            queued_count=len(job_ids),
            skipped_count=skipped_count,
            job_ids=job_ids,
        )

    async def list_revision_suggestions(
        self,
        session: AsyncSession,
        *,
        user: User,
        analysis_id: uuid.UUID,
        ctx: RequestContext | None = None,
    ) -> RevisionSuggestionListOut:
        """Return ethical originality revision advisories for an accessible analysis."""
        context_row = await self._analyses.get_analysis_context_system(
            session, analysis_id=analysis_id
        )
        if context_row is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        analysis, doc, _ver, _campaign = context_row
        await self._authorize_analysis_access(
            session,
            user=user,
            analysis=analysis,
            doc=doc,
            permission=Permission.ANALYSIS_READ,
            ctx=ctx,
        )
        rows = await self._analyses.list_revision_suggestions(session, analysis_id=analysis.id)
        locale = get_current_locale()
        return RevisionSuggestionListOut(
            analysis_id=analysis.id,
            disclaimer=get_disclaimer(locale),
            ethical_notice=get_ethical_notice(locale),
            items=[
                RevisionSuggestionOut(
                    id=row.id,
                    analysis_id=row.analysis_id,
                    span_index=row.span_index,
                    span_start=row.span_start,
                    span_end=row.span_end,
                    span_quote=row.span_quote,
                    explanation=row.explanation,
                    suggestions=list(row.suggestions_json or []),
                    self_check_questions=list(row.self_check_questions_json or []),
                    is_fallback=bool(row.is_fallback),
                    created_at=row.created_at,
                )
                for row in rows
            ],
        )

    async def _read_extracted_text(self, ver: DocumentVersion) -> str:
        if not ver.extracted_text_key:
            return ""
        try:
            buf = bytearray()
            async for chunk in self._storage.get_object_stream(ver.extracted_text_key):
                buf.extend(chunk)
            return bytes(buf).decode("utf-8", errors="replace")
        except Exception:
            return ""

    async def compare_document_versions(
        self,
        session: AsyncSession,
        *,
        user: User,
        document_id: uuid.UUID,
        v1_id: uuid.UUID,
        v2_id: uuid.UUID,
        ctx: RequestContext | None = None,
    ) -> DocumentCompareOut:
        """Compare two analyzed versions of the same document (`delta_ai`, signals, text diff)."""
        doc, _campaign, _actor, scope, _inc = await self._authorize_document_access(
            session,
            user=user,
            document_id=document_id,
            permission=Permission.ANALYSIS_READ,
            ctx=ctx,
        )
        if v1_id == v2_id:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="COMPARE_SAME_VERSION",
                message="Không thể so sánh cùng một phiên bản.",
                message_key="COMPARE_SAME_VERSION",
            )
        ver1 = await self._analyses.get_version_for_document_system(
            session, document_id=document_id, version_id=v1_id
        )
        ver2 = await self._analyses.get_version_for_document_system(
            session, document_id=document_id, version_id=v2_id
        )
        if ver1 is None or ver2 is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )

        a1 = await self._analyses.get_latest_done_for_version(session, version_id=ver1.id)
        a2 = await self._analyses.get_latest_done_for_version(session, version_id=ver2.id)
        if a1 is None or a2 is None:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="ANALYSIS_INCOMPLETE",
                message="Cả hai phiên bản phải hoàn tất phân tích AI trước khi so sánh.",
                message_key="ANALYSIS_INCOMPLETE",
            )

        sigs1 = await self._analyses.list_signals_for_analysis_checked(session, analysis_id=a1.id)
        sigs2 = await self._analyses.list_signals_for_analysis_checked(session, analysis_id=a2.id)
        map1 = {s.signal_name: s for s in sigs1}
        map2 = {s.signal_name: s for s in sigs2}
        ordered_names = list(
            dict.fromkeys([*(s.signal_name for s in sigs1), *(s.signal_name for s in sigs2)])
        )

        locale = get_current_locale()
        signals_diff: list[SignalDiffItem] = []
        for sig_name in ordered_names:
            r1 = map1.get(sig_name)
            r2 = map2.get(sig_name)
            v1_val = _decimal_to_float(r1.value) if r1 is not None else None
            v2_val = _decimal_to_float(r2.value) if r2 is not None else None
            delta_sig = (
                round(v2_val - v1_val, 4) if (v1_val is not None and v2_val is not None) else None
            )
            signals_diff.append(
                SignalDiffItem(
                    signal_name=sig_name,
                    display_name=get_signal_display_name(sig_name, locale=locale),
                    status_v1=cast(SignalStatus, r1.status) if r1 is not None else None,
                    score_v1=v1_val,
                    status_v2=cast(SignalStatus, r2.status) if r2 is not None else None,
                    score_v2=v2_val,
                    delta=delta_sig,
                )
            )

        ai1 = _decimal_to_float(a1.ai_probability) or 0.0
        ai2 = _decimal_to_float(a2.ai_probability) or 0.0
        quotes1 = _extract_span_labels(a1.suspicious_spans)
        quotes2 = _extract_span_labels(a2.suspicious_spans)
        set1 = set(quotes1)
        set2 = set(quotes2)
        spans_v1_cnt = len(a1.suspicious_spans or [])
        spans_v2_cnt = len(a2.suspicious_spans or [])

        text1 = await self._read_extracted_text(ver1)
        text2 = await self._read_extracted_text(ver2)
        sim_scores = await SimilarityRepository().get_latest_scores_for_versions_scoped(
            session, scope=scope, version_ids=[ver1.id, ver2.id]
        )
        sim_v1 = sim_scores.get(ver1.id)
        sim_v2 = sim_scores.get(ver2.id)
        delta_sim = (
            round(sim_v2 - sim_v1, 2) if (sim_v1 is not None and sim_v2 is not None) else None
        )

        return DocumentCompareOut(
            document_id=doc.id,
            document_title=doc.title,
            v1=VersionCompareSummary(
                version_id=ver1.id,
                version_no=ver1.version_no,
                analysis_id=a1.id,
                run_no=int(a1.run_no),
                ai_probability=_decimal_to_float(a1.ai_probability),
                confidence=_decimal_to_float(a1.confidence),
                verdict_level=cast(VerdictLevel | None, a1.verdict_level),
                suspicious_spans_count=spans_v1_cnt,
                completed_at=a1.completed_at,
            ),
            v2=VersionCompareSummary(
                version_id=ver2.id,
                version_no=ver2.version_no,
                analysis_id=a2.id,
                run_no=int(a2.run_no),
                ai_probability=_decimal_to_float(a2.ai_probability),
                confidence=_decimal_to_float(a2.confidence),
                verdict_level=cast(VerdictLevel | None, a2.verdict_level),
                suspicious_spans_count=spans_v2_cnt,
                completed_at=a2.completed_at,
            ),
            delta_ai=round(ai2 - ai1, 2),
            similarity_v1=sim_v1,
            similarity_v2=sim_v2,
            delta_similarity=delta_sim,
            suspicious_spans_v1=spans_v1_cnt,
            suspicious_spans_v2=spans_v2_cnt,
            delta_spans=spans_v2_cnt - spans_v1_cnt,
            resolved_quotes=[q for q in quotes1 if q not in set2],
            new_quotes=[q for q in quotes2 if q not in set1],
            signals_diff=signals_diff,
            diff_lines=_compute_diff_lines(text1, text2),
            disclaimer=get_disclaimer(locale),
        )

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

        derived_prefix = f"users/{analysis.owner_id}/derived/{analysis.id}/"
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
