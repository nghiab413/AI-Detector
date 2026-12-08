"""HTTP-agnostic business logic for Similarity results, privacy masking, citations & rerun."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from http import HTTPStatus
from typing import cast

from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.i18n import get_current_locale, normalize_locale
from app.core.policy import AccessScope, Permission, ResourceContext, authorize
from app.core.rate_limit import AuthRateLimiter
from app.models.campaign import Campaign
from app.models.document import Document, DocumentVersion
from app.models.similarity import SimilarityMatch, SimilarityResult
from app.models.user import User
from app.models.workspace import Workspace
from app.repositories.document_repository import DocumentRepository
from app.repositories.reference_repository import ReferenceRepository
from app.repositories.similarity_repository import SimilarityRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.similarity import (
    CitationDecisionOut,
    CitationDecisionRequest,
    MatchedSourceTypeLiteral,
    MatchedSpanOut,
    MatchTypeLiteral,
    SimilarityMatchOut,
    SimilarityRerunOut,
    SimilarityResultOut,
    SimilarityRunSummaryOut,
    SimilaritySourcePreviewOut,
    SimilarityStatusLiteral,
)
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.jobs import JobService, StagedDispatch
from app.services.queue import JobQueueService
from app.services.storage import StorageService
from app.services.workspace_access import WorkspaceAccessService

_TEXT_PREVIEW_MAX_BYTES = 1_500_000


def _similarity_disclaimer(locale: str) -> str:
    if locale == "en":
        return (
            "Text or image overlap does not equal plagiarism. This result is technical matching "
            "evidence and requires reviewer verification of proper citations."
        )
    return (
        "Trùng khớp ≠ đạo văn. Đây chỉ là bằng chứng đối chiếu kỹ thuật, "
        "cần người kiểm duyệt xác minh trích dẫn hợp lệ."
    )


def _format_masked_label(source_type: str, locale: str) -> str:
    if source_type == "cross_workspace":
        return (
            "Internal partner workspace source"
            if locale == "en"
            else "Nguồn nội bộ từ một workspace đối tác"
        )
    return (
        "Another submission in this workspace"
        if locale == "en"
        else "Một bài nộp khác trong workspace"
    )


def _parse_spans(raw_spans: object, *, mask_target: bool) -> list[MatchedSpanOut]:
    if not isinstance(raw_spans, list):
        return []
    out: list[MatchedSpanOut] = []
    for item in raw_spans:
        if not isinstance(item, dict):
            continue
        out.append(
            MatchedSpanOut(
                source_start=int(item.get("source_start") or 0),
                source_end=int(item.get("source_end") or 0),
                target_start=None
                if mask_target or item.get("target_start") is None
                else int(item["target_start"]),
                target_end=None
                if mask_target or item.get("target_end") is None
                else int(item["target_end"]),
                snippet=str(item.get("snippet") or ""),
                target_snippet=None
                if mask_target or item.get("target_snippet") is None
                else str(item["target_snippet"]),
                word_count=int(item.get("word_count") or 0),
            )
        )
    return out


def _map_match_out(
    match: SimilarityMatch,
    *,
    scope: AccessScope,
    locale: str,
) -> SimilarityMatchOut:
    caller_is_author = scope.workspace_role == "author" and scope.system_role != "admin"
    is_other_sub = match.matched_source_type == "submission"
    must_mask = bool(
        match.is_masked
        or match.matched_source_type == "cross_workspace"
        or (caller_is_author and is_other_sub)
    )
    meta = dict(match.metadata_summary_json or {})
    if must_mask:
        display_label = _format_masked_label(match.matched_source_type, locale)
        shared_tags: list[str] = []
        meta_overlap: list[str] = []
        same_campaign = False
        src_id = None
        doc_id = None
    else:
        raw_title = str(meta.get("title") or "").strip()
        if match.matched_source_type == "reference":
            src_label = str(meta.get("source_label") or "").strip()
            display_label = (
                f"{raw_title} ({src_label})" if raw_title and src_label else raw_title or src_label
            )
        else:
            owner_name = str(meta.get("owner_name") or "").strip()
            ver_no = meta.get("version_no")
            suffix = f"v{ver_no}" if ver_no is not None else ""
            parts = [p for p in (raw_title, suffix, owner_name) if p]
            display_label = (
                " · ".join(parts) if parts else _format_masked_label("submission", locale)
            )
        raw_tags = meta.get("shared_tags")
        shared_tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []
        raw_ov = meta.get("metadata_overlap")
        meta_overlap = [str(f) for f in raw_ov] if isinstance(raw_ov, list) else []
        same_campaign = bool(meta.get("same_campaign", False))
        src_id = match.matched_source_id
        doc_id = match.matched_document_id

    return SimilarityMatchOut(
        id=match.id,
        matched_source_type=(
            "cross_workspace"
            if match.matched_source_type == "cross_workspace"
            else cast(MatchedSourceTypeLiteral, match.matched_source_type)
        ),
        matched_source_id=src_id,
        matched_document_id=doc_id,
        is_masked=must_mask,
        match_type=cast(MatchTypeLiteral, match.match_type),
        similarity_percent=float(match.similarity_percent),
        hamming_distance=match.hamming_distance,
        matched_word_count=int(match.matched_word_count),
        display_label=display_label or _format_masked_label(match.matched_source_type, locale),
        shared_tags=shared_tags,
        metadata_overlap=meta_overlap,
        same_campaign=same_campaign,
        matched_spans=_parse_spans(match.matched_spans_json, mask_target=must_mask),
        accepted_citation=bool(match.accepted_citation),
        citation_note=match.citation_note,
        reviewed_at=match.reviewed_at,
    )


def _to_int(val: object, default: int = 0) -> int:
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val)
    if isinstance(val, str):
        try:
            return int(val)
        except ValueError:
            return default
    return default


def _compute_effective_score(
    result: SimilarityResult,
    matches: list[SimilarityMatch],
) -> float:
    active_matches = [m for m in matches if not m.accepted_citation]
    if not active_matches:
        return 0.0
    total_words = int(result.total_word_count or 0)
    if total_words <= 0:
        return round(max(float(m.similarity_percent) for m in active_matches), 2)

    intervals: list[tuple[int, int]] = []
    for m in active_matches:
        for sp in m.matched_spans_json or []:
            if not isinstance(sp, dict):
                continue
            s0 = _to_int(sp.get("source_start"))
            s1 = _to_int(sp.get("source_end"))
            if s1 > s0:
                intervals.append((s0, s1))
    if not intervals:
        raw_base = float(result.similarity_score or 0.0)
        return round(min(raw_base, max(float(m.similarity_percent) for m in active_matches)), 2)

    # Approximate union ratio cleanly normalized against total matched spans vs original score
    raw_union = 0
    all_intervals: list[tuple[int, int]] = []
    for m in matches:
        for sp in m.matched_spans_json or []:
            if not isinstance(sp, dict):
                continue
            s0 = _to_int(sp.get("source_start"))
            s1 = _to_int(sp.get("source_end"))
            if s1 > s0:
                all_intervals.append((s0, s1))

    def _union_len(pairs: list[tuple[int, int]]) -> int:
        if not pairs:
            return 0
        ordered = sorted(pairs)
        merged_len = 0
        cs, ce = ordered[0]
        for s0, s1 in ordered[1:]:
            if s0 <= ce:
                ce = max(ce, s1)
            else:
                merged_len += ce - cs
                cs, ce = s0, s1
        return merged_len + (ce - cs)

    total_union = _union_len(all_intervals)
    raw_union = _union_len(intervals)
    raw_base = float(result.similarity_score or 0.0)
    if total_union <= 0:
        return raw_base
    return round(min(100.0, max(0.0, raw_base * (raw_union / total_union))), 2)


class SimilarityService:
    """Service layer for similarity reports, citation decisions, previews & reruns."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: StorageService,
        audit: AuditService,
        rate_limiter: AuthRateLimiter | None = None,
        queue: JobQueueService | None = None,
        redis: Redis | None = None,
        sim_repo: SimilarityRepository | None = None,
        doc_repo: DocumentRepository | None = None,
        ref_repo: ReferenceRepository | None = None,
        access_svc: WorkspaceAccessService | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._audit = audit
        self._rate_limiter = rate_limiter
        self._queue = queue
        self._redis = redis
        self._sim = sim_repo or SimilarityRepository()
        self._docs = doc_repo or DocumentRepository()
        self._refs = ref_repo or ReferenceRepository()
        self._access = access_svc or WorkspaceAccessService()

    async def _resolve_doc_scope(
        self,
        session: AsyncSession,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        permission: Permission,
        ctx: RequestContext | None = None,
    ) -> tuple[AccessScope, Document, DocumentVersion]:
        pair = await self._sim.get_document_and_version_system(
            session, document_id=document_id, version_id=version_id
        )
        if pair is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy phiên bản tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        raw_doc, _raw_ver = pair
        actor = await self._access.resolve_actor_context(
            session, user=user, workspace_id=raw_doc.workspace_id
        )
        decision = authorize(
            actor,
            permission,
            ResourceContext(
                workspace_id=raw_doc.workspace_id,
                owner_id=raw_doc.owner_id,
                is_final=raw_doc.is_final,
                is_public_in_workspace=False,
                is_submission_content=True,
            ),
        )
        scoped_pair = await self._sim.get_doc_and_version_scoped(
            session,
            scope=decision.scope,
            document_id=document_id,
            version_id=version_id,
        )
        if scoped_pair is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy phiên bản tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        doc, ver = scoped_pair
        if decision.audit_required and permission == Permission.SIMILARITY_READ:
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
                    metadata={"workspace_id": str(doc.workspace_id), "version_id": str(ver.id)},
                ),
            )
        return decision.scope, doc, ver

    async def _read_text_safe(self, object_key: str | None) -> str | None:
        if not object_key:
            return None
        try:
            raw = await self._storage.get_bytes(object_key, max_bytes=_TEXT_PREVIEW_MAX_BYTES)
            return raw.decode("utf-8", errors="replace")
        except Exception:
            return None

    async def get_version_similarity(
        self,
        session: AsyncSession,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        run_no: int | None = None,
        ctx: RequestContext | None = None,
    ) -> SimilarityResultOut:
        """Return latest (or `run_no`) similarity result with strict role-based masking."""
        scope, doc, ver = await self._resolve_doc_scope(
            session,
            user=user,
            document_id=document_id,
            version_id=version_id,
            permission=Permission.SIMILARITY_READ,
            ctx=ctx,
        )
        runs = await self._sim.list_results_for_version_scoped(
            session, scope=scope, document_id=doc.id, version_id=ver.id
        )
        selected = (
            next((r for r in runs if r.run_no == run_no), None)
            if run_no is not None
            else (runs[0] if runs else None)
        )
        if selected is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="SIMILARITY_NOT_READY",
                message="Phiên bản này chưa có kết quả kiểm tra tương đồng.",
                message_key="SIMILARITY_NOT_READY",
            )

        campaign = await session.get(Campaign, doc.campaign_id) if doc.campaign_id else None
        workspace = await session.get(Workspace, doc.workspace_id)
        threshold = (
            int(campaign.similarity_flag_threshold)
            if campaign is not None
            else (int(workspace.default_similarity_flag_threshold) if workspace else 40)
        )
        locale = normalize_locale(get_current_locale())
        caller_is_author = scope.workspace_role == "author" and scope.system_role != "admin"
        author_visible = True if campaign is None else bool(campaign.similarity_author_visible)
        restricted = caller_is_author and not author_visible

        self_versions = await self._sim.count_other_versions_scoped(
            session, scope=scope, document_id=doc.id, exclude_version_id=ver.id
        )

        if restricted:
            matches_out: list[SimilarityMatchOut] = []
            sim_score: float | None = None
            eff_score: float | None = None
            doc_text: str | None = None
        else:
            raw_matches = await self._sim.list_matches_for_result_scoped(
                session, scope=scope, similarity_result_id=selected.id
            )
            matches_out = [_map_match_out(m, scope=scope, locale=locale) for m in raw_matches]
            sim_score = (
                float(selected.similarity_score) if selected.similarity_score is not None else None
            )
            eff_score = (
                float(selected.effective_similarity_score)
                if selected.effective_similarity_score is not None
                else sim_score
            )
            doc_text = await self._read_text_safe(ver.extracted_text_key)

        flagged_by_sim = bool(sim_score is not None and sim_score >= float(threshold))
        run_summaries = [
            SimilarityRunSummaryOut(
                id=r.id,
                run_no=r.run_no,
                status=cast(SimilarityStatusLiteral, r.status),
                similarity_score=(
                    None if restricted or r.similarity_score is None else float(r.similarity_score)
                ),
                effective_similarity_score=(
                    None
                    if restricted
                    else (
                        float(r.effective_similarity_score)
                        if r.effective_similarity_score is not None
                        else (float(r.similarity_score) if r.similarity_score is not None else None)
                    )
                ),
                created_at=r.created_at,
                completed_at=r.completed_at,
            )
            for r in runs
        ]

        return SimilarityResultOut(
            id=selected.id,
            document_id=doc.id,
            document_version_id=ver.id,
            workspace_id=doc.workspace_id,
            run_no=selected.run_no,
            status=cast(SimilarityStatusLiteral, selected.status),
            similarity_score=sim_score,
            effective_similarity_score=eff_score,
            matched_word_count=0 if restricted else int(selected.matched_word_count),
            total_word_count=int(selected.total_word_count),
            campaign_similarity_flag_threshold=threshold,
            flagged_by_similarity=flagged_by_sim,
            cross_workspace_included=bool(selected.cross_workspace_included),
            exclude_quotes=bool(selected.exclude_quotes),
            exclude_references=bool(selected.exclude_references),
            author_visibility_restricted=restricted,
            self_version_count=self_versions,
            algorithm_version=selected.algorithm_version,
            disclaimer=_similarity_disclaimer(locale),
            limitations=list(selected.limitations_json or []),
            document_text_preview=doc_text,
            runs=run_summaries,
            matches=matches_out,
            error_code=selected.error_code,
            started_at=selected.started_at,
            completed_at=selected.completed_at,
            created_at=selected.created_at,
        )

    async def rerun_version_similarity(
        self,
        session: AsyncSession,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        output_language: str | None = None,
        ctx: RequestContext | None = None,
    ) -> tuple[SimilarityRerunOut, StagedDispatch | None]:
        """Queue a non-overwriting similarity check `run_no + 1` on `arq:analysis`."""
        scope, doc, ver = await self._resolve_doc_scope(
            session,
            user=user,
            document_id=document_id,
            version_id=version_id,
            permission=Permission.SIMILARITY_RERUN,
            ctx=ctx,
        )
        if self._rate_limiter is not None:
            rl = await self._rate_limiter.check_rate_limit(
                namespace="similarity_rerun",
                identifier=str(user.id),
                limit=self._settings.similarity_rerun_rate_limit,
                window_seconds=self._settings.similarity_rerun_window_seconds,
            )
            if not rl.allowed:
                raise AppError(
                    status_code=HTTPStatus.TOO_MANY_REQUESTS,
                    code="RATE_LIMITED",
                    message="Bạn gửi yêu cầu kiểm tra lại tương đồng quá nhanh.",
                    message_key="RATE_LIMITED",
                    headers={"Retry-After": str(rl.retry_after_seconds)},
                )

        if ver.upload_status != "validated":
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="SCAN_CAMPAIGN_POLICY_BLOCKED",
                message="Phiên bản tài liệu chưa được xác thực để kiểm tra tương đồng.",
                message_key="SCAN_CAMPAIGN_POLICY_BLOCKED",
            )
        if doc.is_final:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="SUBMISSION_FINALIZED",
                message="Bài nộp đã được khóa kết luận và không thể chạy lại kiểm tra.",
                message_key="SUBMISSION_FINALIZED",
            )

        existing = await self._sim.find_active_for_version(session, version_id=ver.id)
        if existing is not None:
            return (
                SimilarityRerunOut(
                    similarity_id=existing.id,
                    job_id=None,
                    document_id=doc.id,
                    document_version_id=ver.id,
                    run_no=existing.run_no,
                    status=cast(SimilarityStatusLiteral, existing.status),
                    deduped=True,
                ),
                None,
            )

        campaign = await session.get(Campaign, doc.campaign_id) if doc.campaign_id else None
        workspace = await session.get(Workspace, doc.workspace_id)
        next_run = await self._sim.next_run_no_for_version(session, version_id=ver.id)
        sim_row = SimilarityResult(
            workspace_id=doc.workspace_id,
            document_version_id=ver.id,
            run_no=next_run,
            status="queued",
            cross_workspace_included=(
                bool(workspace.allow_cross_workspace_matching) if workspace else False
            ),
            exclude_quotes=bool(campaign.similarity_exclude_quotes) if campaign else False,
            exclude_references=bool(campaign.similarity_exclude_references) if campaign else False,
            algorithm_version=self._settings.similarity_algorithm_version,
        )
        try:
            async with session.begin_nested():
                await self._sim.add_result(session, sim_row)
        except IntegrityError:
            winner = await self._sim.find_active_for_version(session, version_id=ver.id)
            if winner is not None:
                return (
                    SimilarityRerunOut(
                        similarity_id=winner.id,
                        job_id=None,
                        document_id=doc.id,
                        document_version_id=ver.id,
                        run_no=winner.run_no,
                        status=cast(SimilarityStatusLiteral, winner.status),
                        deduped=True,
                    ),
                    None,
                )
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="SIMILARITY_ALREADY_RUNNING",
                message="Tiến trình kiểm tra tương đồng đang hoạt động cho phiên bản này.",
                message_key="SIMILARITY_ALREADY_RUNNING",
            ) from None

        lang = normalize_locale(output_language or get_current_locale())
        job_svc = JobService(
            settings=self._settings, queue=self._queue, redis=self._redis, audit=self._audit
        )
        job_row, ticket = await job_svc.stage_job(
            session,
            queue_name="analysis",
            job_type="similarity",
            workspace_id=doc.workspace_id,
            created_by=user.id,
            resource_type="document_version",
            resource_id=ver.id,
            arq_func="similarity_check_job",
            args=(str(ver.id),),
            idempotency_key=f"sim_rerun:{ver.id}:{next_run}",
            payload_json={
                "document_id": str(doc.id),
                "version_id": str(ver.id),
                "similarity_id": str(sim_row.id),
                "title": doc.title,
                "output_language": lang,
            },
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="document.similarity_rerun_requested",
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                request_id=ctx.request_id if ctx else None,
                ip_address=ctx.ip_address if ctx else None,
                metadata={
                    "workspace_id": str(doc.workspace_id),
                    "version_id": str(ver.id),
                    "similarity_id": str(sim_row.id),
                    "run_no": next_run,
                    "scope_role": scope.workspace_role or scope.system_role,
                },
            ),
        )
        return (
            SimilarityRerunOut(
                similarity_id=sim_row.id,
                job_id=job_row.id,
                document_id=doc.id,
                document_version_id=ver.id,
                run_no=next_run,
                status="queued",
                deduped=False,
            ),
            ticket,
        )

    async def dispatch_ticket(self, ticket: StagedDispatch | None) -> None:
        """Send a staged worker ticket to arq after transaction commit."""
        if ticket is None:
            return
        job_svc = JobService(
            settings=self._settings, queue=self._queue, redis=self._redis, audit=self._audit
        )
        await job_svc.dispatch_ticket(ticket)

    async def update_citation_decision(
        self,
        session: AsyncSession,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        match_id: uuid.UUID,
        payload: CitationDecisionRequest,
        ctx: RequestContext | None = None,
    ) -> CitationDecisionOut:
        """Allow Reviewer/Owner/Admin to accept/unaccept a match as a valid citation."""
        scope, doc, _ver = await self._resolve_doc_scope(
            session,
            user=user,
            document_id=document_id,
            version_id=version_id,
            permission=Permission.REVIEW_DECIDE,
            ctx=ctx,
        )
        pair = await self._sim.get_match_for_version_scoped(
            session,
            scope=scope,
            document_id=document_id,
            version_id=version_id,
            match_id=match_id,
        )
        if pair is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy nguồn đối chiếu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        sim_result, match_row = pair
        now = datetime.now(UTC)
        match_row.accepted_citation = payload.accepted_citation
        match_row.citation_note = payload.citation_note
        match_row.reviewed_by = user.id
        match_row.reviewed_at = now

        all_matches = await self._sim.list_matches_for_result_scoped(
            session, scope=scope, similarity_result_id=sim_result.id
        )
        effective = _compute_effective_score(sim_result, all_matches)
        sim_result.effective_similarity_score = Decimal(f"{effective:.2f}")
        await session.flush()

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="similarity.citation_updated",
                resource_type="similarity_match",
                resource_id=match_row.id,
                outcome="success",
                request_id=ctx.request_id if ctx else None,
                ip_address=ctx.ip_address if ctx else None,
                metadata={
                    "workspace_id": str(doc.workspace_id),
                    "document_id": str(doc.id),
                    "accepted_citation": payload.accepted_citation,
                    "effective_similarity_score": effective,
                },
            ),
        )
        return CitationDecisionOut(
            match_id=match_row.id,
            similarity_result_id=sim_result.id,
            accepted_citation=bool(match_row.accepted_citation),
            citation_note=match_row.citation_note,
            effective_similarity_score=effective,
            reviewed_at=match_row.reviewed_at,
        )

    async def get_match_source_preview(
        self,
        session: AsyncSession,
        *,
        user: User,
        document_id: uuid.UUID,
        version_id: uuid.UUID,
        match_id: uuid.UUID,
        ctx: RequestContext | None = None,
    ) -> SimilaritySourcePreviewOut:
        """Return aligned full texts for Side-by-Side view to authorized Reviewers only."""
        scope, _doc, ver = await self._resolve_doc_scope(
            session,
            user=user,
            document_id=document_id,
            version_id=version_id,
            permission=Permission.SIMILARITY_READ,
            ctx=ctx,
        )
        # Never expose another submission's text to Authors/Members/Guests
        if scope.workspace_role != "reviewer" and scope.system_role != "admin":
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message="Chỉ người kiểm duyệt mới có thể xem nội dung tài liệu nguồn đối chiếu.",
                message_key="FORBIDDEN",
            )

        pair = await self._sim.get_match_for_version_scoped(
            session,
            scope=scope,
            document_id=document_id,
            version_id=version_id,
            match_id=match_id,
        )
        if pair is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy nguồn đối chiếu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        _sim_result, match_row = pair
        if match_row.is_masked or match_row.matched_source_type == "cross_workspace":
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="SIMILARITY_MATCH_MASKED",
                message="Không thể xem văn bản từ nguồn liên workspace đã ẩn danh.",
                message_key="SIMILARITY_MATCH_MASKED",
            )

        source_text = (await self._read_text_safe(ver.extracted_text_key)) or ""
        target_text = ""
        title = ""
        source_label: str | None = None

        if match_row.matched_source_type == "submission" and match_row.matched_document_id:
            if match_row.matched_source_id is not None:
                cand_pair = await self._sim.get_doc_and_version_scoped(
                    session,
                    scope=scope,
                    document_id=match_row.matched_document_id,
                    version_id=match_row.matched_source_id,
                )
                if cand_pair is not None:
                    cand_doc, cand_ver = cand_pair
                    title = cand_doc.title
                    target_text = (await self._read_text_safe(cand_ver.extracted_text_key)) or ""
        elif match_row.matched_source_type == "reference" and match_row.matched_source_id:
            ref_doc = await self._refs.get_active(
                session, scope=scope, reference_id=match_row.matched_source_id
            )
            if ref_doc is not None:
                title = ref_doc.title
                source_label = ref_doc.source_label
                target_text = (await self._read_text_safe(ref_doc.extracted_text_key)) or ""

        src_type: MatchedSourceTypeLiteral = (
            "reference" if match_row.matched_source_type == "reference" else "submission"
        )
        return SimilaritySourcePreviewOut(
            match_id=match_row.id,
            matched_source_type=src_type,
            title=title or str(match_row.metadata_summary_json.get("title") or ""),
            source_label=source_label,
            source_text=source_text,
            target_text=target_text,
            matched_spans=_parse_spans(match_row.matched_spans_json, mask_target=False),
        )
