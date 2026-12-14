"""Worker task for isolated plagiarism / similarity checks on `arq:analysis` (Phase 10)."""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.i18n import normalize_locale
from app.models.campaign import Campaign
from app.models.document import Document, DocumentVersion
from app.models.job import Job
from app.models.similarity import ReferenceDocument, SimilarityMatch, SimilarityResult
from app.models.user import User
from app.models.workspace import Workspace
from app.repositories.notification_repository import NotificationRepository
from app.repositories.similarity_repository import HydratedSubmissionCandidate, SimilarityRepository
from app.schemas.audit import AuditEventCreate
from app.services.audit import AuditService
from app.services.notifications import NotificationDispatchPlan, NotificationService
from app.services.realtime import RealtimePublisher
from app.services.similarity_cache import (
    CachedSimilarityOutcome,
    build_similarity_cache_key,
    get_cached_similarity,
    get_corpus_version_token,
    set_cached_similarity,
)
from app.services.storage import StorageService
from app.similarity import (
    ImageHashPair,
    TokenizedDocument,
    align_candidate_tokens,
    build_winnowing_fingerprints,
    compare_image_hash_pairs,
    compute_metadata_overlap,
    compute_union_similarity_score,
    normalize_document_text,
    tokenize_vietnamese_document,
)
from app.similarity.alignment import subtract_template_tokens
from app.workers.job_runner import (
    JobCancelledError,
    advance_job_progress,
    fail_or_retry_worker_job,
    finish_worker_job,
    is_job_cancel_requested,
    start_worker_job,
)

logger = structlog.get_logger(__name__)

_DOWNLOAD_SEMAPHORE_LIMIT = 8


@dataclass(frozen=True, slots=True)
class _PreparedSimContext:
    document_id: uuid.UUID
    version_id: uuid.UUID
    workspace_id: uuid.UUID
    owner_id: uuid.UUID
    similarity_id: uuid.UUID
    run_no: int
    media_kind: str
    sha256: str
    extracted_text_key: str | None
    image_phash: str | None
    image_dhash: str | None
    embedded_image_hashes: list[dict[str, object]]
    meta_json: dict[str, object]
    doc_title: str
    campaign_id: uuid.UUID | None
    campaign_title: str | None
    folder_id: uuid.UUID | None
    version_no: int
    threshold: float
    exclude_quotes: bool
    exclude_references: bool
    allow_cross_workspace: bool
    language: str
    algorithm_version: str


@dataclass(slots=True)
class _ComputedMatch:
    source_type: Literal["submission", "reference", "cross_workspace"]
    source_id: uuid.UUID | None
    document_id: uuid.UUID | None
    workspace_id: uuid.UUID | None
    is_masked: bool
    match_type: Literal["text_exact", "text_winnowing", "image_sha256", "image_perceptual"]
    similarity_percent: float
    hamming_distance: int | None
    matched_word_count: int
    matched_spans: list[dict[str, object]]
    metadata_summary: dict[str, object]
    covered_tokens: set[int]


def _default_limitations(lang: str) -> list[str]:
    if lang == "en":
        return [
            (
                "Similarity scores reflect text or perceptual image overlap against indexed "
                "workspace/reference corpora only and do NOT prove plagiarism."
            ),
            (
                "Properly quoted citations, domain terminology, administrative templates, and "
                "legal texts can legitimately trigger high overlap scores."
            ),
        ]
    return [
        (
            "Kết quả chỉ phản ánh mức độ trùng khớp văn bản/hình ảnh trong kho đối chiếu, "
            "KHÔNG phải kết luận đạo văn."
        ),
        (
            "Các trích dẫn đúng quy chuẩn, thuật ngữ chuyên ngành, mẫu biểu hành chính hoặc "
            "văn bản quy phạm pháp luật có thể tạo trùng khớp hợp lệ."
        ),
    ]


async def _prepare_sim_context(
    session: AsyncSession,
    *,
    version_id: uuid.UUID,
    resolved_job_id: uuid.UUID | None,
    settings: Settings,
    explicit_lang: str | None,
) -> _PreparedSimContext | None:
    sim_repo = SimilarityRepository()
    ver = await session.get(DocumentVersion, version_id)
    doc = await session.get(Document, ver.document_id) if ver is not None else None
    if ver is None or doc is None or doc.deleted_at is not None:
        return None
    if ver.upload_status != "validated":
        raise RuntimeError("DOCUMENT_VERSION_NOT_VALIDATED")

    campaign = await session.get(Campaign, doc.campaign_id) if doc.campaign_id else None
    workspace = await session.get(Workspace, doc.workspace_id)
    owner = await session.get(User, doc.owner_id)
    job = await session.get(Job, resolved_job_id) if resolved_job_id is not None else None
    job_payload = dict(job.payload_json or {}) if job is not None else {}
    job_lang_raw = job_payload.get("output_language")
    lang = normalize_locale(
        explicit_lang
        or (str(job_lang_raw) if isinstance(job_lang_raw, str) else None)
        or (owner.locale if owner is not None else "vi")
    )

    threshold = (
        float(campaign.similarity_flag_threshold)
        if campaign is not None
        else (float(workspace.default_similarity_flag_threshold) if workspace is not None else 40.0)
    )
    exclude_quotes = bool(campaign.similarity_exclude_quotes) if campaign is not None else False
    exclude_refs = bool(campaign.similarity_exclude_references) if campaign is not None else False
    allow_cross = bool(workspace.allow_cross_workspace_matching) if workspace is not None else False

    sim_row: SimilarityResult | None = None
    pre_id_raw = job_payload.get("similarity_id")
    if isinstance(pre_id_raw, str):
        try:
            cand = await session.get(SimilarityResult, uuid.UUID(pre_id_raw))
            if cand is not None and cand.document_version_id == ver.id:
                sim_row = cand
        except ValueError:
            sim_row = None

    if sim_row is None:
        sim_row = await sim_repo.find_active_for_version(session, version_id=ver.id)

    now = datetime.now(UTC)
    if sim_row is None:
        next_run = await sim_repo.next_run_no_for_version(session, version_id=ver.id)
        sim_row = SimilarityResult(
            workspace_id=doc.workspace_id,
            document_version_id=ver.id,
            run_no=next_run,
            status="running",
            cross_workspace_included=allow_cross,
            exclude_quotes=exclude_quotes,
            exclude_references=exclude_refs,
            algorithm_version=settings.similarity_algorithm_version,
            started_at=now,
        )
        await sim_repo.add_result(session, sim_row)
    else:
        sim_row.status = "running"
        sim_row.started_at = sim_row.started_at or now
        sim_row.error_code = None

    return _PreparedSimContext(
        document_id=doc.id,
        version_id=ver.id,
        workspace_id=doc.workspace_id,
        owner_id=doc.owner_id,
        similarity_id=sim_row.id,
        run_no=sim_row.run_no,
        media_kind=ver.media_kind,
        sha256=(ver.sha256 or "").lower(),
        extracted_text_key=ver.extracted_text_key,
        image_phash=ver.image_phash,
        image_dhash=ver.image_dhash,
        embedded_image_hashes=list(ver.embedded_image_hashes_json or []),
        meta_json=dict(ver.extracted_meta_json or {}),
        doc_title=doc.title,
        campaign_id=doc.campaign_id,
        campaign_title=campaign.title if campaign is not None else None,
        folder_id=doc.folder_id,
        version_no=ver.version_no,
        threshold=threshold,
        exclude_quotes=exclude_quotes,
        exclude_references=exclude_refs,
        allow_cross_workspace=allow_cross,
        language=lang,
        algorithm_version=sim_row.algorithm_version,
    )


async def _fetch_text_safe(storage: StorageService, key: str | None) -> str:
    if not key:
        return ""
    try:
        raw = await storage.get_bytes(key, max_bytes=3_000_000)
        return normalize_document_text(raw.decode("utf-8", errors="replace"))
    except Exception:
        return ""


async def _download_texts_batch(
    storage: StorageService, key_map: dict[tuple[str, uuid.UUID], str | None]
) -> dict[tuple[str, uuid.UUID], str]:
    sem = asyncio.Semaphore(_DOWNLOAD_SEMAPHORE_LIMIT)

    async def _one(
        key_id: tuple[str, uuid.UUID], s3_key: str | None
    ) -> tuple[tuple[str, uuid.UUID], str]:
        async with sem:
            return key_id, await _fetch_text_safe(storage, s3_key)

    pairs = await asyncio.gather(*(_one(k, v) for k, v in key_map.items()))
    return dict(pairs)


def _match_embedded_hashes(
    source_hashes: list[dict[str, object]],
    target_hashes: list[dict[str, object]],
) -> tuple[Literal["image_sha256", "image_perceptual"], float, int] | None:
    best: tuple[Literal["image_sha256", "image_perceptual"], float, int] | None = None
    for s_raw in source_hashes:
        s_pair = ImageHashPair(
            sha256=str(s_raw.get("sha256") or ""),
            phash=str(s_raw.get("phash")) if s_raw.get("phash") else None,
            dhash=str(s_raw.get("dhash")) if s_raw.get("dhash") else None,
        )
        for t_raw in target_hashes:
            t_pair = ImageHashPair(
                sha256=str(t_raw.get("sha256") or ""),
                phash=str(t_raw.get("phash")) if t_raw.get("phash") else None,
                dhash=str(t_raw.get("dhash")) if t_raw.get("dhash") else None,
            )
            res = compare_image_hash_pairs(s_pair, t_pair)
            if res is not None and (best is None or res[1] > best[1]):
                best = res
    return best


def _mask_spans_for_cross_workspace(spans: list[dict[str, object]]) -> list[dict[str, object]]:
    return [
        {
            "source_start": sp["source_start"],
            "source_end": sp["source_end"],
            "target_start": None,
            "target_end": None,
            "snippet": sp.get("snippet", ""),
            "target_snippet": None,
            "word_count": sp.get("word_count", 0),
        }
        for sp in spans
    ]


async def _evaluate_document_matches(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    ctx_info: _PreparedSimContext,
    storage: StorageService,
    settings: Settings,
) -> tuple[float, int, int, list[_ComputedMatch], bool]:
    sim_repo = SimilarityRepository()
    raw_text = await _fetch_text_safe(storage, ctx_info.extracted_text_key)
    tokenized = tokenize_vietnamese_document(
        raw_text,
        exclude_quotes=ctx_info.exclude_quotes,
        exclude_references=ctx_info.exclude_references,
    )
    query_fps = build_winnowing_fingerprints(tokenized)
    query_hashes = [fp.hash_value for fp in query_fps]

    async with session_factory() as session:
        fp_hits = await sim_repo.retrieve_fingerprint_candidates_system(
            session,
            target_workspace_id=ctx_info.workspace_id,
            target_document_id=ctx_info.document_id,
            hash_values=query_hashes,
            allow_cross_workspace=ctx_info.allow_cross_workspace,
            limit=settings.similarity_max_candidates,
        )
        meta_cands: list[tuple[str, uuid.UUID]] = []
        if len(fp_hits) < 3:
            meta_cands = await sim_repo.retrieve_metadata_trgm_candidates_system(
                session,
                workspace_id=ctx_info.workspace_id,
                target_document_id=ctx_info.document_id,
                title_query=ctx_info.doc_title,
                limit=settings.similarity_max_meta_candidates,
            )
        ordered_cands: list[tuple[str, uuid.UUID]] = []
        seen_cands: set[tuple[str, uuid.UUID]] = set()
        for hit in fp_hits:
            pair = (hit.source_type, hit.source_id)
            if pair not in seen_cands:
                seen_cands.add(pair)
                ordered_cands.append(pair)
        for pair in meta_cands:
            if pair not in seen_cands:
                seen_cands.add(pair)
                ordered_cands.append(pair)

        sub_ids = [sid for stype, sid in ordered_cands if stype == "submission"]
        ref_ids = [sid for stype, sid in ordered_cands if stype == "reference"]
        sub_map: dict[
            uuid.UUID, HydratedSubmissionCandidate
        ] = await sim_repo.load_submission_candidates_batch_system(session, version_ids=sub_ids)
        ref_map: dict[uuid.UUID, ReferenceDocument] = await sim_repo.load_references_batch_system(
            session, reference_ids=ref_ids
        )
        source_tags = await sim_repo.list_document_tag_names_system(
            session, document_id=ctx_info.document_id
        )

    text_keys: dict[tuple[str, uuid.UUID], str | None] = {}
    for vid, cand in sub_map.items():
        text_keys[("submission", vid)] = cand.version.extracted_text_key
    for rid, ref in ref_map.items():
        text_keys[("reference", rid)] = ref.extracted_text_key
    cand_texts = await _download_texts_batch(storage, text_keys)

    computed: list[_ComputedMatch] = []
    covered_sets: list[set[int]] = []
    cross_used = False

    template_excluded_tokens: set[int] = set()
    for rid, ref_doc in ref_map.items():
        if not ref_doc.is_template_exclusion:
            continue
        tpl_raw = cand_texts.get(("reference", rid), "")
        if not tpl_raw:
            continue
        tpl_tok: TokenizedDocument = tokenize_vietnamese_document(tpl_raw)
        tpl_aligned = align_candidate_tokens(tokenized, tpl_tok)
        if tpl_aligned is not None:
            template_excluded_tokens.update(tpl_aligned.covered_token_indices)

    for stype, sid in ordered_cands:
        if stype == "reference":
            ref_check = ref_map.get(sid)
            if ref_check is not None and ref_check.is_template_exclusion:
                continue
        cand_raw = cand_texts.get((stype, sid), "")
        if not cand_raw:
            continue
        cand_tok: TokenizedDocument = tokenize_vietnamese_document(cand_raw)
        aligned = align_candidate_tokens(tokenized, cand_tok)
        if aligned is None:
            continue
        if template_excluded_tokens:
            aligned = subtract_template_tokens(
                aligned,
                excluded_tokens=template_excluded_tokens,
                total_countable_tokens=tokenized.total_countable_words,
            )
            if aligned is None:
                continue

        raw_spans: list[dict[str, object]] = [
            {
                "source_start": sp.source_start,
                "source_end": sp.source_end,
                "target_start": sp.target_start,
                "target_end": sp.target_end,
                "snippet": sp.snippet,
                "target_snippet": sp.target_snippet,
                "word_count": sp.word_count,
            }
            for sp in aligned.matched_spans
        ]

        if stype == "submission":
            sub_cand = sub_map.get(sid)
            if sub_cand is None:
                continue
            is_cross = sub_cand.document.workspace_id != ctx_info.workspace_id
            if is_cross:
                cross_used = True
                computed.append(
                    _ComputedMatch(
                        source_type="cross_workspace",
                        source_id=None,
                        document_id=None,
                        workspace_id=sub_cand.document.workspace_id,
                        is_masked=True,
                        match_type=aligned.match_type,
                        similarity_percent=aligned.similarity_percent,
                        hamming_distance=None,
                        matched_word_count=aligned.matched_word_count,
                        matched_spans=_mask_spans_for_cross_workspace(raw_spans),
                        metadata_summary={},
                        covered_tokens=aligned.covered_token_indices,
                    )
                )
            else:
                meta_ov = compute_metadata_overlap(
                    ctx_info.meta_json,
                    dict(sub_cand.version.extracted_meta_json or {}),
                    source_tags=source_tags,
                    target_tags=sub_cand.tags,
                    same_campaign=(
                        ctx_info.campaign_id is not None
                        and ctx_info.campaign_id == sub_cand.document.campaign_id
                    ),
                    same_folder=(
                        ctx_info.folder_id is not None
                        and ctx_info.folder_id == sub_cand.document.folder_id
                    ),
                )
                meta_ov["title"] = sub_cand.document.title
                meta_ov["owner_name"] = sub_cand.owner_name
                meta_ov["version_no"] = sub_cand.version.version_no
                computed.append(
                    _ComputedMatch(
                        source_type="submission",
                        source_id=sub_cand.version.id,
                        document_id=sub_cand.document.id,
                        workspace_id=sub_cand.document.workspace_id,
                        is_masked=False,
                        match_type=aligned.match_type,
                        similarity_percent=aligned.similarity_percent,
                        hamming_distance=None,
                        matched_word_count=aligned.matched_word_count,
                        matched_spans=raw_spans,
                        metadata_summary=meta_ov,
                        covered_tokens=aligned.covered_token_indices,
                    )
                )
        else:
            ref_doc = ref_map.get(sid)
            if ref_doc is None:
                continue
            meta_ov = compute_metadata_overlap(
                ctx_info.meta_json,
                dict(ref_doc.metadata_json or {}),
                source_tags=source_tags,
                target_tags=set(),
                same_campaign=False,
                same_folder=False,
            )
            meta_ov["title"] = ref_doc.title
            meta_ov["source_label"] = ref_doc.source_label
            computed.append(
                _ComputedMatch(
                    source_type="reference",
                    source_id=ref_doc.id,
                    document_id=None,
                    workspace_id=ref_doc.workspace_id,
                    is_masked=False,
                    match_type=aligned.match_type,
                    similarity_percent=aligned.similarity_percent,
                    hamming_distance=None,
                    matched_word_count=aligned.matched_word_count,
                    matched_spans=raw_spans,
                    metadata_summary=meta_ov,
                    covered_tokens=aligned.covered_token_indices,
                )
            )
        covered_sets.append(aligned.covered_token_indices)

    score, matched_words = compute_union_similarity_score(covered_sets, tokenized.countable_count)

    # Also compare embedded images inside PDF/DOCX cleanly
    if ctx_info.embedded_image_hashes:
        img_matches, img_cross = await _evaluate_image_matches(
            session_factory,
            ctx_info=ctx_info,
            settings=settings,
            override_source_hashes=ctx_info.embedded_image_hashes,
        )
        cross_used = cross_used or img_cross
        existing_pairs = {(m.source_type, m.source_id, m.match_type) for m in computed}
        for im in img_matches:
            key = (im.source_type, im.source_id, im.match_type)
            if key not in existing_pairs:
                computed.append(im)
        if tokenized.countable_count == 0 and img_matches:
            score = max(m.similarity_percent for m in img_matches)

    computed.sort(key=lambda item: item.similarity_percent, reverse=True)
    return score, matched_words, tokenized.countable_count, computed, cross_used


async def _evaluate_image_matches(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    ctx_info: _PreparedSimContext,
    settings: Settings,
    override_source_hashes: list[dict[str, object]] | None = None,
) -> tuple[list[_ComputedMatch], bool]:
    sim_repo = SimilarityRepository()
    src_hashes: list[dict[str, object]]
    if override_source_hashes is not None:
        src_hashes = list(override_source_hashes)
    else:
        src_hashes = [
            {
                "sha256": ctx_info.sha256,
                "phash": ctx_info.image_phash,
                "dhash": ctx_info.image_dhash,
            }
        ]
    async with session_factory() as session:
        sub_imgs, ref_imgs = await sim_repo.list_image_candidates_system(
            session,
            target_workspace_id=ctx_info.workspace_id,
            target_document_id=ctx_info.document_id,
            allow_cross_workspace=ctx_info.allow_cross_workspace,
        )

    matches: list[_ComputedMatch] = []
    cross_used = False
    for ver, doc, owner_label in sub_imgs:
        target_list: list[dict[str, object]] = []
        if ver.media_kind == "image":
            target_list.append(
                {
                    "sha256": ver.sha256 or "",
                    "phash": ver.image_phash,
                    "dhash": ver.image_dhash,
                }
            )
        target_list.extend(ver.embedded_image_hashes_json or [])
        res = _match_embedded_hashes(src_hashes, target_list)
        if res is None:
            continue
        match_type, pct, hamming = res
        is_cross = doc.workspace_id != ctx_info.workspace_id
        if is_cross:
            cross_used = True
            matches.append(
                _ComputedMatch(
                    source_type="cross_workspace",
                    source_id=None,
                    document_id=None,
                    workspace_id=doc.workspace_id,
                    is_masked=True,
                    match_type=match_type,
                    similarity_percent=pct,
                    hamming_distance=hamming,
                    matched_word_count=0,
                    matched_spans=[],
                    metadata_summary={},
                    covered_tokens=set(),
                )
            )
        else:
            matches.append(
                _ComputedMatch(
                    source_type="submission",
                    source_id=ver.id,
                    document_id=doc.id,
                    workspace_id=doc.workspace_id,
                    is_masked=False,
                    match_type=match_type,
                    similarity_percent=pct,
                    hamming_distance=hamming,
                    matched_word_count=0,
                    matched_spans=[],
                    metadata_summary={
                        "title": doc.title,
                        "owner_name": owner_label,
                        "version_no": ver.version_no,
                        "same_campaign": (
                            ctx_info.campaign_id is not None
                            and ctx_info.campaign_id == doc.campaign_id
                        ),
                    },
                    covered_tokens=set(),
                )
            )

    for ref in ref_imgs:
        target_list = []
        if ref.media_kind == "image":
            target_list.append(
                {
                    "sha256": ref.sha256 or "",
                    "phash": ref.image_phash,
                    "dhash": ref.image_dhash,
                }
            )
        target_list.extend(ref.embedded_image_hashes_json or [])
        res = _match_embedded_hashes(src_hashes, target_list)
        if res is None:
            continue
        match_type, pct, hamming = res
        matches.append(
            _ComputedMatch(
                source_type="reference",
                source_id=ref.id,
                document_id=None,
                workspace_id=ref.workspace_id,
                is_masked=False,
                match_type=match_type,
                similarity_percent=pct,
                hamming_distance=hamming,
                matched_word_count=0,
                matched_spans=[],
                metadata_summary={
                    "title": ref.title,
                    "source_label": ref.source_label,
                },
                covered_tokens=set(),
            )
        )

    matches.sort(key=lambda item: item.similarity_percent, reverse=True)
    return matches[: settings.similarity_max_candidates], cross_used


def _serialize_matches_for_cache(matches: list[_ComputedMatch]) -> list[dict[str, object]]:
    return [
        {
            "source_type": m.source_type,
            "source_id": str(m.source_id) if m.source_id else None,
            "document_id": str(m.document_id) if m.document_id else None,
            "workspace_id": str(m.workspace_id) if m.workspace_id else None,
            "is_masked": m.is_masked,
            "match_type": m.match_type,
            "similarity_percent": m.similarity_percent,
            "hamming_distance": m.hamming_distance,
            "matched_word_count": m.matched_word_count,
            "matched_spans": m.matched_spans,
            "metadata_summary": m.metadata_summary,
        }
        for m in matches
    ]


def _obj_to_float(val: object, default: float = 0.0) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        try:
            return float(val)
        except ValueError:
            return default
    return default


def _obj_to_int(val: object, default: int = 0) -> int:
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, (int, float)):
        return int(val)
    if isinstance(val, str):
        try:
            return int(val)
        except ValueError:
            return default
    return default


def _hydrate_matches_from_cache(raw: list[dict[str, object]]) -> list[_ComputedMatch]:
    out: list[_ComputedMatch] = []
    for item in raw:
        raw_sid = item.get("source_id")
        raw_did = item.get("document_id")
        raw_wid = item.get("workspace_id")
        raw_hamming = item.get("hamming_distance")
        raw_src_type = str(item.get("source_type", "submission"))
        src_type: Literal["submission", "reference", "cross_workspace"] = (
            raw_src_type  # type: ignore[assignment]
            if raw_src_type in ("submission", "reference", "cross_workspace")
            else "submission"
        )
        raw_mtype = str(item.get("match_type", "text_winnowing"))
        m_type: Literal["text_exact", "text_winnowing", "image_sha256", "image_perceptual"] = (
            raw_mtype  # type: ignore[assignment]
            if raw_mtype in ("text_exact", "text_winnowing", "image_sha256", "image_perceptual")
            else "text_winnowing"
        )
        raw_spans = item.get("matched_spans")
        spans_list: list[dict[str, object]] = (
            [dict(sp) for sp in raw_spans if isinstance(sp, dict)]
            if isinstance(raw_spans, list)
            else []
        )
        raw_meta = item.get("metadata_summary")
        meta_dict: dict[str, object] = (
            {str(k): v for k, v in raw_meta.items()} if isinstance(raw_meta, dict) else {}
        )
        out.append(
            _ComputedMatch(
                source_type=src_type,
                source_id=uuid.UUID(str(raw_sid)) if raw_sid else None,
                document_id=uuid.UUID(str(raw_did)) if raw_did else None,
                workspace_id=uuid.UUID(str(raw_wid)) if raw_wid else None,
                is_masked=bool(item.get("is_masked", False)),
                match_type=m_type,
                similarity_percent=_obj_to_float(item.get("similarity_percent")),
                hamming_distance=_obj_to_int(raw_hamming) if raw_hamming is not None else None,
                matched_word_count=_obj_to_int(item.get("matched_word_count")),
                matched_spans=spans_list,
                metadata_summary=meta_dict,
                covered_tokens=set(),
            )
        )
    return out


async def _stage_similarity_notifications(
    session: AsyncSession,
    *,
    notif_svc: NotificationService,
    doc: Document,
    ver: DocumentVersion,
    ctx_info: _PreparedSimContext,
    similarity_score: float,
    is_flagged: bool,
    reviewers: list[uuid.UUID],
) -> tuple[list[NotificationDispatchPlan], list[uuid.UUID]]:
    plans: list[NotificationDispatchPlan] = []
    camp_suffix = f" ({ctx_info.campaign_title})" if ctx_info.campaign_title else ""
    pct = f"{similarity_score:.1f}%"
    link_path = (
        f"/documents/{doc.id}/analysis?workspace_id={doc.workspace_id}"
        f"&version_id={ver.id}&tab=similarity"
    )
    meta = {
        "document_id": str(doc.id),
        "version_id": str(ver.id),
        "similarity_id": str(ctx_info.similarity_id),
        "run_no": ctx_info.run_no,
        "similarity_score": round(similarity_score, 2),
        "flagged": is_flagged,
    }
    owner_plan = await notif_svc.create_and_stage_notifications(
        session,
        recipient_ids=[doc.owner_id],
        workspace_id=doc.workspace_id,
        event_type="similarity.completed",
        title=f"Hoàn tất đối chiếu tương đồng: {doc.title}",
        body=f"Tài liệu {doc.title} (v{ver.version_no}){camp_suffix} đạt {pct} tương đồng.",
        link_path=link_path,
        metadata_json=meta,
        dedupe_prefix=f"sim_done:{ctx_info.similarity_id}",
    )
    plans.append(owner_plan)
    other_reviewers = [r for r in reviewers if r != doc.owner_id]
    if is_flagged and other_reviewers:
        rev_plan = await notif_svc.create_and_stage_notifications(
            session,
            recipient_ids=other_reviewers,
            workspace_id=doc.workspace_id,
            event_type="submission.flagged",
            title=f"Cảnh báo ngưỡng tương đồng: {doc.title}",
            body=(
                f"Tài liệu {doc.title} (v{ver.version_no}){camp_suffix} đạt {pct}, "
                f"vượt ngưỡng tương đồng {int(ctx_info.threshold)}%."
            ),
            link_path=link_path,
            metadata_json=meta,
            dedupe_prefix=f"sim_flag:{ctx_info.similarity_id}",
        )
        plans.append(rev_plan)
    recipients = list(dict.fromkeys([doc.owner_id, *reviewers]))
    return plans, recipients


async def _mark_sim_failure(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    similarity_id: uuid.UUID | None,
    error_code: str,
) -> None:
    if similarity_id is None:
        return
    repo = SimilarityRepository()
    async with session_factory() as session:
        await repo.mark_stale_failed_system(
            session, similarity_id=similarity_id, error_code=error_code
        )
        await session.commit()


async def process_similarity_check(
    *,
    version_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    redis: Redis | None = None,
    queue: Any = None,
    job_id: uuid.UUID | None = None,
    output_language: str | None = None,
) -> str:
    """Run text winnowing / image perceptual similarity check inside `worker-analysis`."""
    sim_repo = SimilarityRepository()
    notif_repo = NotificationRepository()
    notif_svc = NotificationService(settings=settings, queue=queue, redis=redis)
    audit = AuditService(ip_hash_salt=settings.db_password.get_secret_value())
    publisher = RealtimePublisher(redis, settings) if redis is not None else None

    resolved_job_id, skipped = await start_worker_job(
        session_factory=session_factory,
        settings=settings,
        redis=redis,
        job_id=job_id,
        resource_type="document_version",
        resource_id=version_id,
        job_type="similarity",
    )
    if skipped:
        return "cancelled"

    ctx_info: _PreparedSimContext | None = None
    try:
        async with session_factory() as session:
            ctx_info = await _prepare_sim_context(
                session,
                version_id=version_id,
                resolved_job_id=resolved_job_id,
                settings=settings,
                explicit_lang=output_language,
            )
            await session.commit()

        if ctx_info is None:
            return "skipped"

        if resolved_job_id is not None and await is_job_cancel_requested(
            session_factory, job_id=resolved_job_id, redis=redis
        ):
            raise JobCancelledError

        corpus_ver = await get_corpus_version_token(
            redis,
            workspace_id=ctx_info.workspace_id,
            allow_cross_workspace=ctx_info.allow_cross_workspace,
        )
        cache_key = build_similarity_cache_key(
            version_sha256=ctx_info.sha256 or str(ctx_info.version_id),
            workspace_id=ctx_info.workspace_id,
            corpus_version=corpus_ver,
            exclude_quotes=ctx_info.exclude_quotes,
            exclude_references=ctx_info.exclude_references,
            allow_cross_workspace=ctx_info.allow_cross_workspace,
        )
        cached = await get_cached_similarity(redis, cache_key=cache_key)

        if cached is not None:
            score = cached.similarity_score
            matched_words = cached.matched_word_count
            total_words = cached.total_word_count
            cross_used = cached.cross_workspace_included
            computed_matches = _hydrate_matches_from_cache(cached.matches)
        else:
            if ctx_info.media_kind == "image":
                computed_matches, cross_used = await _evaluate_image_matches(
                    session_factory, ctx_info=ctx_info, settings=settings
                )
                score = max((m.similarity_percent for m in computed_matches), default=0.0)
                matched_words = 0
                total_words = 0
            else:
                (
                    score,
                    matched_words,
                    total_words,
                    computed_matches,
                    cross_used,
                ) = await _evaluate_document_matches(
                    session_factory,
                    ctx_info=ctx_info,
                    storage=storage,
                    settings=settings,
                )
            await set_cached_similarity(
                redis,
                cache_key=cache_key,
                outcome=CachedSimilarityOutcome(
                    similarity_score=score,
                    matched_word_count=matched_words,
                    total_word_count=total_words,
                    cross_workspace_included=cross_used,
                    matches=_serialize_matches_for_cache(computed_matches),
                ),
            )

        await advance_job_progress(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            job_id=resolved_job_id,
            progress=80,
        )

        is_flagged = float(score) >= ctx_info.threshold
        now = datetime.now(UTC)
        sim_payload: dict[str, object]
        doc_payload: dict[str, object]
        plans: list[NotificationDispatchPlan]
        recipients: list[uuid.UUID]

        async with session_factory() as session:
            sim_row = await session.get(SimilarityResult, ctx_info.similarity_id)
            ver = await session.get(DocumentVersion, ctx_info.version_id)
            doc = await session.get(Document, ver.document_id) if ver is not None else None
            if sim_row is None or ver is None or doc is None or doc.deleted_at is not None:
                await session.rollback()
                return "skipped"

            score_dec = Decimal(f"{min(100.0, max(0.0, score)):.2f}")
            sim_row.status = "completed"
            sim_row.similarity_score = score_dec
            sim_row.effective_similarity_score = score_dec
            sim_row.matched_word_count = matched_words
            sim_row.total_word_count = total_words
            sim_row.cross_workspace_included = cross_used
            sim_row.corpus_version = corpus_ver
            sim_row.limitations_json = _default_limitations(ctx_info.language)
            sim_row.completed_at = now
            sim_row.error_code = None

            match_rows = [
                SimilarityMatch(
                    similarity_result_id=sim_row.id,
                    matched_source_type=m.source_type,
                    matched_source_id=None if m.is_masked else m.source_id,
                    matched_document_id=None if m.is_masked else m.document_id,
                    matched_workspace_id=m.workspace_id,
                    is_masked=m.is_masked,
                    match_type=m.match_type,
                    similarity_percent=Decimal(f"{min(100.0, max(0.0, m.similarity_percent)):.2f}"),
                    hamming_distance=m.hamming_distance,
                    matched_word_count=m.matched_word_count,
                    matched_spans_json=m.matched_spans,
                    metadata_summary_json={} if m.is_masked else m.metadata_summary,
                )
                for m in computed_matches
            ]
            await sim_repo.add_matches(session, match_rows)

            if (
                is_flagged
                and not doc.is_final
                and doc.submission_status in ("submitted", "scanning", "pending_review", "flagged")
            ):
                doc.submission_status = "flagged"

            await audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=doc.owner_id,
                    event_type="document.similarity_completed",
                    resource_type="document",
                    resource_id=doc.id,
                    outcome="success",
                    metadata={
                        "version_id": str(ver.id),
                        "similarity_id": str(sim_row.id),
                        "run_no": sim_row.run_no,
                        "similarity_score": round(score, 2),
                        "threshold": ctx_info.threshold,
                        "flagged": is_flagged,
                        "matches_count": len(match_rows),
                    },
                ),
            )
            reviewers = await notif_repo.list_workspace_reviewer_ids_system(
                session, workspace_id=doc.workspace_id
            )
            plans, recipients = await _stage_similarity_notifications(
                session,
                notif_svc=notif_svc,
                doc=doc,
                ver=ver,
                ctx_info=ctx_info,
                similarity_score=score,
                is_flagged=is_flagged,
                reviewers=reviewers,
            )
            sim_payload = {
                "similarity_id": str(sim_row.id),
                "document_id": str(doc.id),
                "version_id": str(ver.id),
                "workspace_id": str(doc.workspace_id),
                "run_no": sim_row.run_no,
                "status": "completed",
                "similarity_score": round(score, 2),
            }
            doc_payload = {
                "document_id": str(doc.id),
                "workspace_id": str(doc.workspace_id),
                "version_id": str(ver.id),
                "submission_status": doc.submission_status,
                "upload_status": ver.upload_status,
            }
            await session.commit()

        await finish_worker_job(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            job_id=resolved_job_id,
            result_json=sim_payload,
        )
        for plan in plans:
            await notif_svc.emit_post_commit(plan)
        if publisher is not None:
            await publisher.publish_to_users(
                recipients, event_type="document.updated", data=doc_payload
            )
            await publisher.publish_to_users(
                recipients, event_type="similarity.completed", data=sim_payload
            )
        return "completed"
    except JobCancelledError:
        await _mark_sim_failure(
            session_factory,
            similarity_id=ctx_info.similarity_id if ctx_info else None,
            error_code="SIMILARITY_CANCELLED",
        )
        return "cancelled"
    except Exception as exc:
        logger.exception("similarity_check_failed", version_id=str(version_id))
        await _mark_sim_failure(
            session_factory,
            similarity_id=ctx_info.similarity_id if ctx_info else None,
            error_code="SIMILARITY_FAILED",
        )
        await fail_or_retry_worker_job(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            queue=queue,
            job_id=resolved_job_id,
            error_code="SIMILARITY_FAILED",
            error_message=str(exc),
            retryable=False,
        )
        return "failed"
