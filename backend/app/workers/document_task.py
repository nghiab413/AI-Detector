"""Isolated worker tasks for Phase 7 document validation, hashing, extraction, & trash purge."""

import asyncio
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import structlog
from PIL import Image
from scipy.fft import dct
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.campaign import Campaign
from app.models.document import Document, DocumentVersion
from app.repositories.document_repository import DocumentRepository
from app.repositories.system_settings_repository import SystemSettingsRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.extraction import ValidationResult
from app.schemas.file import MAX_DOC_BYTES, FileCategory
from app.services.audit import AuditService
from app.services.storage import StorageService
from app.workers.extractors import extract_docx, extract_image, extract_pdf
from app.workers.validator import validate_file_path

logger = structlog.get_logger(__name__)

_TIMEOUT_REJECT_REASON = "Tệp mất quá nhiều thời gian xử lý và đã bị từ chối."
_INTERNAL_REJECT_REASON = "Không thể xác thực tệp một cách an toàn."


def _bits_to_hex(bits: np.ndarray) -> str:
    val = 0
    for bit in bits.flat:
        val = (val << 1) | int(bool(bit))
    return f"{val:016x}"


def compute_image_perceptual_hashes(image_path: Path) -> tuple[str | None, str | None]:
    """Compute 64-bit `(pHash, dHash)` hex strings via Pillow + SciPy DCT safely."""
    try:
        with Image.open(image_path) as img:
            gray = img.convert("L")
            dhash_img = gray.resize((9, 8), Image.Resampling.LANCZOS)
            dhash_arr = np.asarray(dhash_img, dtype=np.int16)
            dhash_bits = dhash_arr[:, 1:] > dhash_arr[:, :-1]
            dhash_hex = _bits_to_hex(dhash_bits)

            phash_img = gray.resize((32, 32), Image.Resampling.LANCZOS)
            phash_arr = np.asarray(phash_img, dtype=np.float64)
            dct_rows = dct(phash_arr, type=2, axis=0, norm="ortho")
            dct_2d = dct(dct_rows, type=2, axis=1, norm="ortho")
            low_freq = dct_2d[:8, :8]
            ac_coeffs = low_freq.flatten()[1:]
            median_val = float(np.median(ac_coeffs))
            phash_bits = low_freq > median_val
            phash_hex = _bits_to_hex(phash_bits)
            return phash_hex, dhash_hex
    except Exception:
        return None, None


def _validate_and_extract_sync(
    file_path: Path,
    *,
    work_dir: Path,
    expected_category: FileCategory,
    enable_ocr: bool,
    ocr_timeout_seconds: float,
) -> tuple[ValidationResult, str, int | None, str | None, str | None]:
    """Run CPU-bound magic-byte validation, extraction, and pHash/dHash cleanly."""
    validation = validate_file_path(file_path, expected_category=expected_category)
    if not validation.valid:
        return validation, "", None, None, None

    if validation.file_category == "image":
        img_dto = extract_image(
            file_path,
            work_dir=work_dir,
            sha256=validation.sha256,
            enable_ocr=enable_ocr,
            ocr_timeout_seconds=ocr_timeout_seconds,
        )
        phash, dhash = compute_image_perceptual_hashes(file_path)
        text = img_dto.ocr_text.strip()
        words = len(text.split()) if text else None
        return validation, text, words, phash, dhash

    if validation.file_category == "pdf":
        pdf_dto = extract_pdf(file_path, sha256=validation.sha256)
        text = "\n\n".join(p.strip() for p in pdf_dto.pages if p.strip())
        words = len(text.split()) if text else 0
        return validation, text, words, None, None

    docx_dto = extract_docx(file_path, sha256=validation.sha256)
    text = "\n".join(docx_dto.paragraphs)
    words = len(text.split()) if text else 0
    return validation, text, words, None, None


async def _download_to_temp(storage: StorageService, *, object_key: str, dest_path: Path) -> None:
    with dest_path.open("wb") as handle:
        async for chunk in storage.get_object_stream(object_key):
            handle.write(chunk)


async def _mark_version_failed(
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    audit: AuditService,
    *,
    version_id: uuid.UUID,
    reason_code_or_msg: str,
    delete_s3_object: bool = True,
) -> None:
    obj_to_delete: str | None = None
    owner_id: uuid.UUID | None = None
    doc_id: uuid.UUID | None = None

    async with session_factory() as session:
        ver = await session.get(DocumentVersion, version_id)
        if ver is None:
            return
        doc = await session.get(Document, ver.document_id)
        ver.upload_status = "failed"
        ver.validation_error = reason_code_or_msg[:255]
        obj_to_delete = ver.object_key
        if doc is not None:
            owner_id = doc.owner_id
            doc_id = doc.id
            if doc.current_version_id is None and ver.version_no == 1:
                doc.submission_status = "rejected"
        await audit.record(
            session,
            AuditEventCreate(
                actor_user_id=owner_id,
                event_type="document.version_validation_failed",
                resource_type="document",
                resource_id=doc_id,
                outcome="blocked",
                metadata={"version_id": str(version_id), "reason": reason_code_or_msg[:255]},
            ),
        )
        await session.commit()

    if delete_s3_object and obj_to_delete:
        await storage.delete_object(obj_to_delete)


async def process_document_version_validation(
    *,
    version_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
) -> str:
    """Validate uploaded DocumentVersion bytes, enforce SHA-256 dedupe, and extract text/hashes."""
    audit = AuditService(ip_hash_salt=settings.db_password.get_secret_value())
    repo = DocumentRepository()
    settings_repo = SystemSettingsRepository()

    async with session_factory() as session:
        ver = await session.get(DocumentVersion, version_id)
        if ver is None or ver.upload_status not in ("pending", "uploaded"):
            return "skipped"
        doc = await session.get(Document, ver.document_id)
        if doc is None or doc.deleted_at is not None:
            return "skipped"
        campaign = await session.get(Campaign, doc.campaign_id) if doc.campaign_id else None
        global_cap_mb = await settings_repo.get_max_upload_size_mb(
            session, default=settings.default_max_upload_size_mb
        )

        ver.upload_status = "uploaded"
        object_key = ver.object_key
        expected_cat: FileCategory = (
            "image"
            if ver.media_kind == "image"
            else ("pdf" if ver.mime_type == "application/pdf" else "docx")
        )
        allowed_mimes = set(campaign.allowed_mime_types) if campaign is not None else None
        max_bytes = (
            min(campaign.max_file_size_mb, global_cap_mb) * 1024 * 1024
            if campaign is not None
            else min(MAX_DOC_BYTES, global_cap_mb * 1024 * 1024)
        )
        ws_id = doc.workspace_id
        owner_id = doc.owner_id
        campaign_id = doc.campaign_id
        await session.commit()

    base_temp = Path(settings.worker_temp_dir)
    job_dir = base_temp / f"docv_{uuid.uuid4().hex}"
    job_dir.mkdir(parents=True, exist_ok=True)
    local_file = job_dir / "input.bin"

    try:
        await asyncio.wait_for(
            _download_to_temp(storage, object_key=object_key, dest_path=local_file),
            timeout=settings.worker_validate_timeout_seconds,
        )
        validation, extracted_text, word_count, phash, dhash = await asyncio.wait_for(
            asyncio.to_thread(
                _validate_and_extract_sync,
                local_file,
                work_dir=job_dir,
                expected_category=expected_cat,
                enable_ocr=settings.enable_ocr,
                ocr_timeout_seconds=settings.ocr_timeout_seconds,
            ),
            timeout=settings.worker_validate_timeout_seconds,
        )
    except TimeoutError:
        await _mark_version_failed(
            session_factory,
            storage,
            audit,
            version_id=version_id,
            reason_code_or_msg=_TIMEOUT_REJECT_REASON,
        )
        return "failed"
    except Exception:
        logger.exception("document_validation_crash", version_id=str(version_id))
        await _mark_version_failed(
            session_factory,
            storage,
            audit,
            version_id=version_id,
            reason_code_or_msg=_INTERNAL_REJECT_REASON,
        )
        return "failed"
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)

    if not validation.valid or validation.detected_mime is None:
        await _mark_version_failed(
            session_factory,
            storage,
            audit,
            version_id=version_id,
            reason_code_or_msg=validation.reject_reason or _INTERNAL_REJECT_REASON,
        )
        return "failed"

    if allowed_mimes is not None and validation.detected_mime not in allowed_mimes:
        await _mark_version_failed(
            session_factory,
            storage,
            audit,
            version_id=version_id,
            reason_code_or_msg="DOCUMENT_MIME_NOT_ALLOWED",
        )
        return "failed"

    if validation.size_bytes > max_bytes:
        await _mark_version_failed(
            session_factory,
            storage,
            audit,
            version_id=version_id,
            reason_code_or_msg="DOCUMENT_SIZE_EXCEEDED",
        )
        return "failed"

    sha_lower = validation.sha256.lower()
    cross_author_dup = False
    if campaign_id is not None:
        async with session_factory() as session:
            matches = await repo.find_campaign_hash_matches_system(
                session,
                campaign_id=campaign_id,
                sha256_lower=sha_lower,
                exclude_version_id=version_id,
            )
        same_author = any(match_owner == owner_id for _doc_id, match_owner in matches)
        if same_author:
            await _mark_version_failed(
                session_factory,
                storage,
                audit,
                version_id=version_id,
                reason_code_or_msg="DUPLICATE_SUBMISSION_BY_SAME_AUTHOR",
                delete_s3_object=True,
            )
            return "failed"
        cross_author_dup = any(match_owner != owner_id for _doc_id, match_owner in matches)

    extracted_key: str | None = None
    if extracted_text:
        extracted_key = f"workspaces/{ws_id}/users/{owner_id}/derived/{version_id}_text.txt"
        await storage.put_bytes(
            object_key=extracted_key,
            data=extracted_text.encode("utf-8"),
            content_type="text/plain; charset=utf-8",
        )

    async with session_factory() as session:
        ver = await session.get(DocumentVersion, version_id)
        doc = await session.get(Document, ver.document_id) if ver is not None else None
        if ver is None or doc is None:
            return "skipped"
        ver.mime_type = validation.detected_mime
        ver.media_kind = "image" if validation.file_category == "image" else "document"
        ver.size_bytes = validation.size_bytes
        ver.sha256 = sha_lower
        ver.extracted_text_key = extracted_key
        ver.word_count = word_count
        ver.image_phash = phash
        ver.image_dhash = dhash
        ver.upload_status = "validated"
        ver.validation_error = None

        doc.current_version_id = ver.id
        if doc.submission_status == "submitted":
            doc.submission_status = "pending_review"
        if cross_author_dup:
            doc.has_cross_author_duplicate = True

        await audit.record(
            session,
            AuditEventCreate(
                actor_user_id=owner_id,
                event_type="document.version_validated",
                resource_type="document",
                resource_id=doc.id,
                outcome="success",
                metadata={
                    "version_id": str(ver.id),
                    "version_no": ver.version_no,
                    "cross_author_dup": cross_author_dup,
                },
            ),
        )
        await session.commit()

    return "validated"


async def run_scheduled_trash_purge(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    now: datetime | None = None,
) -> dict[str, int]:
    """Idempotent cron task removing Trash items whose `purge_after <= now` + S3 artifacts."""
    repo = DocumentRepository()
    audit = AuditService(ip_hash_salt=settings.db_password.get_secret_value())
    cutoff = now or datetime.now(UTC)

    purged_docs = 0
    purged_objects = 0

    async with session_factory() as session:
        expired = await repo.list_expired_trash_system(session, now=cutoff)
        for doc in expired:
            keys = await repo.list_version_storage_keys_system(session, document_id=doc.id)
            purged_objects += await storage.delete_objects(keys)
            await audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=doc.deleted_by,
                    event_type="document.trash_auto_purged",
                    resource_type="document",
                    resource_id=doc.id,
                    outcome="success",
                    metadata={"workspace_id": str(doc.workspace_id), "keys_removed": len(keys)},
                ),
            )
            await repo.delete_document_row(session, doc)
            purged_docs += 1
        await session.commit()

    return {"purged_documents": purged_docs, "purged_objects": purged_objects}
