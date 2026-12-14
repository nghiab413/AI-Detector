"""Worker tasks on `queue: default` for PDF+QR and formula-safe CSV/XLSX exports."""

import hashlib
import uuid
from datetime import UTC, datetime

import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.evidence_pack import EvidencePdfEntry, build_evidence_pack_zip
from app.core.pdf_report import (
    PdfReportPayload,
    generate_verification_pdf,
    sign_pdf_verification,
)
from app.core.spreadsheet import build_csv_bytes, build_xlsx_bytes
from app.models.job import Job
from app.models.sharing_export_api import ExportArtifact
from app.repositories.share_export_repository import ShareExportRepository
from app.services.realtime import RealtimePublisher
from app.services.storage import StorageService

logger = structlog.get_logger(__name__)


async def _emit_job_progress(
    redis: Redis | None,
    settings: Settings,
    *,
    user_id: uuid.UUID,
    job: Job,
    export_id: uuid.UUID,
) -> None:
    if redis is None:
        return
    try:
        pub = RealtimePublisher(redis, settings)
        await pub.publish_to_users(
            [user_id],
            event_type="job.updated",
            data={
                "job_id": str(job.id),
                "job_type": job.job_type,
                "status": job.status,
                "progress": job.progress,
                "resource_type": job.resource_type,
                "resource_id": str(export_id),
                "error_code": job.error_code,
            },
        )
    except Exception:
        logger.warning("export_job_sse_publish_failed", export_id=str(export_id))


async def _mark_export_failed(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    export_id: uuid.UUID,
    job_id: uuid.UUID,
    error_code: str,
    redis: Redis | None,
    settings: Settings,
) -> None:
    now = datetime.now(UTC)
    async with session_factory() as session:
        artifact = await session.get(ExportArtifact, export_id)
        job = await session.get(Job, job_id)
        actor_id: uuid.UUID | None = None
        if artifact is not None:
            artifact.status = "failed"
            artifact.error_code = error_code[:64]
            actor_id = artifact.created_by
        if job is not None:
            job.status = "failed"
            job.error_code = error_code[:64]
            job.finished_at = now
            actor_id = actor_id or job.created_by
        await session.commit()
        if job is not None and actor_id is not None:
            await _emit_job_progress(
                redis, settings, user_id=actor_id, job=job, export_id=export_id
            )


async def process_pdf_export(
    *,
    export_id: uuid.UUID,
    job_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    redis: Redis | None = None,
) -> str:
    """Render PDF+QR verification report, upload to RustFS, and sign HMAC."""
    repo = ShareExportRepository()
    try:
        async with session_factory() as session:
            artifact = await session.get(ExportArtifact, export_id)
            job = await session.get(Job, job_id)
            if artifact is None or job is None:
                return "missing"

            now = datetime.now(UTC)
            artifact.status = "running"
            job.status = "running"
            job.progress = 20
            job.started_at = job.started_at or now
            await session.commit()
            await _emit_job_progress(
                redis, settings, user_id=artifact.created_by, job=job, export_id=export_id
            )

            meta = dict(artifact.meta_json) if isinstance(artifact.meta_json, dict) else {}
            raw_ver_id = meta.get("document_version_id")
            version_id = uuid.UUID(str(raw_ver_id)) if raw_ver_id else None
            (
                doc,
                ver,
                ws,
                campaign,
                owner,
                analysis,
                sigs,
                sim,
            ) = await repo.load_pdf_export_context_system(
                session, document_id=artifact.resource_id, version_id=version_id
            )
            if doc is None:
                raise ValueError("DOCUMENT_NOT_FOUND")

            ai_prob = (
                float(analysis.ai_probability)
                if analysis is not None and analysis.ai_probability is not None
                else None
            )
            ai_conf = (
                float(analysis.confidence)
                if analysis is not None and analysis.confidence is not None
                else None
            )
            ai_summary = analysis.explanation if analysis is not None else None
            signals_list = [
                (
                    s.signal_name,
                    "high" if s.value is not None and float(s.value) >= 0.7 else "medium",
                    f"{float(s.value):.2f}" if s.value is not None else "0.00",
                )
                for s in sigs
            ]

            include_sim = bool(meta.get("include_similarity", True))
            sim_score: float | None = None
            if include_sim and sim is not None:
                raw_s = (
                    sim.effective_similarity_score
                    if sim.effective_similarity_score is not None
                    else sim.similarity_score
                )
                if raw_s is not None:
                    sim_score = float(raw_s)

            anonymize = bool(meta.get("anonymize_author", False))
            locale = str(meta.get("locale", "vi"))
            author_label = (
                None
                if anonymize
                else (owner.display_name or owner.email if owner is not None else None)
            )
            verify_code = artifact.verify_code or f"vrf_{artifact.id.hex[:20]}"
            verify_url = f"{settings.public_origin.rstrip('/')}/verify/{verify_code}"
            exported_at_dt = datetime.now(UTC)
            exported_at_iso = exported_at_dt.isoformat()

            payload = PdfReportPayload(
                export_id=str(artifact.id),
                verify_code=verify_code,
                verify_url=verify_url,
                locale=locale,
                exported_at=exported_at_dt,
                workspace_name=ws.name if ws is not None else "Workspace",
                campaign_title=campaign.title if campaign is not None else None,
                document_ref=f"DOC-{str(doc.id)[:8].upper()}",
                document_title=doc.title,
                author_display=author_label,
                anonymized=anonymize,
                file_sha256=ver.sha256 if ver is not None else None,
                submission_status=doc.submission_status,
                ai_probability=ai_prob,
                ai_confidence=ai_conf,
                ai_explanation=ai_summary,
                signals=tuple(signals_list),
                similarity_included=include_sim,
                similarity_score=sim_score,
                similarity_sources=(),
                reviews=(),
            )

            pdf_bytes, pdf_sha256 = generate_verification_pdf(payload)
            hmac_sig = sign_pdf_verification(
                secret=settings.effective_pdf_qr_hmac_secret(),
                export_id=str(artifact.id),
                pdf_sha256=pdf_sha256,
                exported_at_iso=exported_at_iso,
            )

            object_key = f"workspaces/{artifact.workspace_id}/exports/{artifact.id}.pdf"
            await storage.put_bytes(
                object_key=object_key,
                data=pdf_bytes,
                content_type="application/pdf",
            )

            meta["exported_at_iso"] = exported_at_iso
            meta["ai_probability"] = ai_prob
            meta["similarity_score"] = sim_score

            artifact.status = "completed"
            artifact.object_key = object_key
            artifact.filename = f"aidetector-report-{str(doc.id)[:8]}.pdf"
            artifact.size_bytes = len(pdf_bytes)
            artifact.sha256 = pdf_sha256
            artifact.verify_code = verify_code
            artifact.hmac_signature = hmac_sig
            artifact.meta_json = meta
            artifact.error_code = None

            job.status = "completed"
            job.progress = 100
            job.finished_at = datetime.now(UTC)
            job.result_json = {
                "export_id": str(artifact.id),
                "verify_code": verify_code,
                "sha256": pdf_sha256,
            }
            await session.commit()
            await _emit_job_progress(
                redis, settings, user_id=artifact.created_by, job=job, export_id=export_id
            )
            return "completed"
    except Exception as exc:
        logger.warning("export_pdf_failed", export_id=str(export_id), error=str(exc))
        await _mark_export_failed(
            session_factory,
            export_id=export_id,
            job_id=job_id,
            error_code="EXPORT_PDF_FAILED",
            redis=redis,
            settings=settings,
        )
        return "failed"


async def process_tabular_export(
    *,
    export_id: uuid.UUID,
    job_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    redis: Redis | None = None,
) -> str:
    """Build formula-safe CSV (UTF-8 BOM) or XLSX summary and upload to RustFS."""
    repo = ShareExportRepository()
    try:
        async with session_factory() as session:
            artifact = await session.get(ExportArtifact, export_id)
            job = await session.get(Job, job_id)
            if artifact is None or job is None:
                return "missing"

            now = datetime.now(UTC)
            artifact.status = "running"
            job.status = "running"
            job.progress = 25
            job.started_at = job.started_at or now
            await session.commit()
            await _emit_job_progress(
                redis, settings, user_id=artifact.created_by, job=job, export_id=export_id
            )

            meta = dict(artifact.meta_json) if isinstance(artifact.meta_json, dict) else {}
            fmt = str(meta.get("format", "csv"))
            locale = str(meta.get("locale", "vi"))
            raw_cid = meta.get("campaign_id")
            status_filter = meta.get("status")
            owner_only_uid = meta.get("owner_only_user_id")

            row_tuples = await repo.load_tabular_export_rows_system(
                session,
                workspace_id=artifact.workspace_id,
                campaign_id=uuid.UUID(str(raw_cid)) if raw_cid else None,
                status_filter=str(status_filter) if isinstance(status_filter, str) else None,
                owner_only_user_id=(uuid.UUID(str(owner_only_uid)) if owner_only_uid else None),
            )

            if locale == "en":
                headers = [
                    "Document ID",
                    "Title",
                    "Author",
                    "Status",
                    "AI Probability (%)",
                    "Similarity Score (%)",
                    "Created At (UTC)",
                ]
            else:
                headers = [
                    "Mã tài liệu",
                    "Tiêu đề",
                    "Tác giả",
                    "Trạng thái",
                    "Xác suất AI (%)",
                    "Điểm tương đồng (%)",
                    "Thời gian tạo (UTC)",
                ]

            rows: list[list[object]] = []
            for doc, owner, ai_val, sim_val in row_tuples:
                author_name = (
                    (owner.display_name or owner.email) if owner is not None else str(doc.owner_id)
                )
                rows.append(
                    [
                        str(doc.id),
                        doc.title,
                        author_name,
                        doc.submission_status,
                        ai_val if ai_val is not None else "",
                        sim_val if sim_val is not None else "",
                        doc.created_at.isoformat(),
                    ]
                )

            if fmt == "evidence_zip":
                flagged_pdfs: list[EvidencePdfEntry] = []
                for doc, owner, ai_val, sim_val in row_tuples:
                    if doc.submission_status not in ("flagged", "rejected", "appealed"):
                        continue
                    if len(flagged_pdfs) >= 25:
                        break
                    author_label = (
                        (owner.display_name or owner.email)
                        if owner is not None
                        else str(doc.owner_id)
                    )
                    verify_code = f"evp_{doc.id.hex[:12]}"
                    verify_url = f"{settings.public_origin.rstrip('/')}/verify/{verify_code}"
                    pdf_payload = PdfReportPayload(
                        export_id=str(artifact.id),
                        verify_code=verify_code,
                        verify_url=verify_url,
                        locale="en" if locale == "en" else "vi",
                        exported_at=datetime.now(UTC),
                        workspace_name=str(artifact.workspace_id)[:8],
                        campaign_title=str(raw_cid)[:8] if raw_cid else None,
                        document_ref=str(doc.id)[:8],
                        document_title=doc.title,
                        author_display=author_label,
                        anonymized=False,
                        file_sha256=None,
                        submission_status=doc.submission_status,
                        ai_probability=ai_val,
                        ai_confidence=None,
                        ai_explanation=None,
                        signals=(),
                        similarity_included=sim_val is not None,
                        similarity_score=sim_val,
                        similarity_sources=(),
                        reviews=(),
                    )
                    pdf_bytes, _pdf_sha256 = generate_verification_pdf(pdf_payload)
                    flagged_pdfs.append(
                        EvidencePdfEntry(
                            document_id=str(doc.id),
                            title=doc.title,
                            pdf_bytes=pdf_bytes,
                        )
                    )
                data_bytes = build_evidence_pack_zip(
                    workspace_id=str(artifact.workspace_id),
                    campaign_id=str(raw_cid) if raw_cid else None,
                    headers=headers,
                    rows=rows,
                    flagged_pdfs=flagged_pdfs,
                )
                ext = "zip"
                mime = "application/zip"
            elif fmt == "xlsx":
                data_bytes = build_xlsx_bytes("Submissions", headers, rows)
                ext = "xlsx"
                mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            else:
                data_bytes = build_csv_bytes(headers, rows)
                ext = "csv"
                mime = "text/csv; charset=utf-8"

            digest = hashlib.sha256(data_bytes).hexdigest()
            object_key = f"workspaces/{artifact.workspace_id}/exports/{artifact.id}.{ext}"
            await storage.put_bytes(
                object_key=object_key,
                data=data_bytes,
                content_type=mime,
            )

            artifact.status = "completed"
            artifact.object_key = object_key
            artifact.filename = f"aidetector-submissions-{str(artifact.workspace_id)[:8]}.{ext}"
            artifact.size_bytes = len(data_bytes)
            artifact.sha256 = digest
            artifact.error_code = None

            job.status = "completed"
            job.progress = 100
            job.finished_at = datetime.now(UTC)
            job.result_json = {
                "export_id": str(artifact.id),
                "rows": len(rows),
                "sha256": digest,
            }
            await session.commit()
            await _emit_job_progress(
                redis, settings, user_id=artifact.created_by, job=job, export_id=export_id
            )
            return "completed"
    except Exception as exc:
        logger.warning("export_tabular_failed", export_id=str(export_id), error=str(exc))
        await _mark_export_failed(
            session_factory,
            export_id=export_id,
            job_id=job_id,
            error_code="EXPORT_TABULAR_FAILED",
            redis=redis,
            settings=settings,
        )
        return "failed"
