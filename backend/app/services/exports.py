"""Layer 3: HTTP-agnostic PDF+QR, CSV/XLSX Export & Public Verification service."""

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.pdf_report import verify_pdf_hmac
from app.core.policy import AccessScope
from app.models.job import Job
from app.models.sharing_export_api import ExportArtifact
from app.repositories.job_repository import JobRepository
from app.repositories.share_export_repository import ShareExportRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.sharing_export_api import (
    ExportArtifactOut,
    ExportDownloadResponse,
    ExportStatusLiteral,
    ExportTypeLiteral,
    PdfExportCreateRequest,
    PublicVerifyResponse,
    TabularExportCreateRequest,
)
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.storage import StorageService


@dataclass(frozen=True, slots=True)
class ExportWorkerDispatch:
    """Post-commit worker task for `worker-default` export generation."""

    job_type: str
    export_id: uuid.UUID
    job_id: uuid.UUID


def map_export_out(row: ExportArtifact, *, public_origin: str) -> ExportArtifactOut:
    """Map `ExportArtifact` ORM model into public DTO (never exposing `object_key`)."""
    origin = public_origin.rstrip("/")
    verify_url = f"{origin}/verify/{row.verify_code}" if row.verify_code else None
    return ExportArtifactOut(
        id=row.id,
        workspace_id=row.workspace_id,
        created_by=row.created_by,
        job_id=row.job_id,
        export_type=cast(ExportTypeLiteral, row.export_type),
        resource_id=row.resource_id,
        status=cast(ExportStatusLiteral, row.status),
        filename=row.filename,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        verify_code=row.verify_code,
        verify_url=verify_url,
        error_code=row.error_code,
        expires_at=row.expires_at,
        created_at=row.created_at,
    )


class ExportService:
    """Business logic for asynchronous PDF+QR, CSV/XLSX exports and `/public/verify/{code}`."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: StorageService,
        audit: AuditService,
        repo: ShareExportRepository | None = None,
        job_repo: JobRepository | None = None,
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._audit = audit
        self._repo = repo or ShareExportRepository()
        self._job_repo = job_repo or JobRepository()

    async def create_pdf_export(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: PdfExportCreateRequest,
        ctx: RequestContext,
    ) -> tuple[ExportArtifactOut, ExportWorkerDispatch]:
        """Stage a PDF+QR export artifact and background job on `queue: default`."""
        doc = await self._repo.get_document_scoped(session, scope=scope, document_id=document_id)
        if doc is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )

        export_id = uuid.uuid4()
        verify_code = f"vrf_{secrets.token_urlsafe(18)}"
        expires_at = datetime.now(UTC) + timedelta(hours=self._settings.export_ttl_hours)
        job = await self._job_repo.add(
            session,
            Job(
                workspace_id=doc.workspace_id,
                created_by=scope.actor_id,
                job_type="export_pdf",
                queue_name="default",
                resource_type="export_artifact",
                resource_id=export_id,
                status="queued",
                progress=0,
            ),
        )
        artifact = await self._repo.create_export_artifact(
            session,
            artifact=ExportArtifact(
                id=export_id,
                workspace_id=doc.workspace_id,
                created_by=scope.actor_id,
                job_id=job.id,
                export_type="pdf_report",
                resource_id=doc.id,
                status="queued",
                verify_code=verify_code,
                meta_json={
                    "document_version_id": (
                        str(payload.document_version_id)
                        if payload.document_version_id
                        else (str(doc.current_version_id) if doc.current_version_id else None)
                    ),
                    "anonymize_author": payload.anonymize_author,
                    "include_similarity": payload.include_similarity,
                    "locale": payload.locale,
                },
                expires_at=expires_at,
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="export.pdf_requested",
                actor_user_id=scope.actor_id,
                resource_type="export_artifact",
                resource_id=artifact.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"document_id": str(doc.id), "verify_code": verify_code},
            ),
        )
        return (
            map_export_out(artifact, public_origin=self._settings.public_origin),
            ExportWorkerDispatch(
                job_type="generate_pdf_export_job", export_id=artifact.id, job_id=job.id
            ),
        )

    async def create_tabular_export(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        payload: TabularExportCreateRequest,
        ctx: RequestContext,
    ) -> tuple[ExportArtifactOut, ExportWorkerDispatch]:
        """Stage a role-scoped CSV (UTF-8 BOM) or XLSX export job on `queue: default`."""
        assert scope.workspace_id is not None
        export_id = uuid.uuid4()
        if payload.format == "csv":
            export_type = "csv_summary"
        elif payload.format == "xlsx":
            export_type = "xlsx_summary"
        else:
            export_type = "evidence_zip"
        expires_at = datetime.now(UTC) + timedelta(hours=self._settings.export_ttl_hours)
        job = await self._job_repo.add(
            session,
            Job(
                workspace_id=scope.workspace_id,
                created_by=scope.actor_id,
                job_type="export_tabular",
                queue_name="default",
                resource_type="export_artifact",
                resource_id=export_id,
                status="queued",
                progress=0,
            ),
        )
        artifact = await self._repo.create_export_artifact(
            session,
            artifact=ExportArtifact(
                id=export_id,
                workspace_id=scope.workspace_id,
                created_by=scope.actor_id,
                job_id=job.id,
                export_type=export_type,
                resource_id=payload.campaign_id or scope.workspace_id,
                status="queued",
                meta_json={
                    "format": payload.format,
                    "campaign_id": str(payload.campaign_id) if payload.campaign_id else None,
                    "status": payload.status,
                    "locale": payload.locale,
                    "owner_only_user_id": str(scope.actor_id) if scope.owner_only else None,
                },
                expires_at=expires_at,
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="export.tabular_requested",
                actor_user_id=scope.actor_id,
                resource_type="export_artifact",
                resource_id=artifact.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"format": payload.format, "owner_only": scope.owner_only},
            ),
        )
        return (
            map_export_out(artifact, public_origin=self._settings.public_origin),
            ExportWorkerDispatch(
                job_type="generate_tabular_export_job", export_id=artifact.id, job_id=job.id
            ),
        )

    async def get_export(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        export_id: uuid.UUID,
    ) -> ExportArtifactOut:
        """Return export artifact status & metadata enforcing workspace/owner isolation."""
        artifact = await self._repo.get_export_scoped(session, scope=scope, export_id=export_id)
        if artifact is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tệp xuất báo cáo.",
                message_key="RESOURCE_NOT_FOUND",
            )
        return map_export_out(artifact, public_origin=self._settings.public_origin)

    async def get_export_download_url(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        export_id: uuid.UUID,
    ) -> ExportDownloadResponse:
        """Issue short-lived presigned GET (`Content-Disposition: attachment`) for ready export."""
        artifact = await self._repo.get_export_scoped(session, scope=scope, export_id=export_id)
        if artifact is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tệp xuất báo cáo.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if artifact.expires_at <= datetime.now(UTC):
            raise AppError(
                status_code=HTTPStatus.GONE,
                code="EXPORT_EXPIRED",
                message="Tệp xuất báo cáo đã hết hạn lưu trữ.",
                message_key="EXPORT_EXPIRED",
            )
        if artifact.status != "completed" or not artifact.object_key:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="EXPORT_NOT_READY",
                message="Báo cáo xuất chưa hoàn tất.",
                message_key="EXPORT_NOT_READY",
            )

        mime = (
            "application/pdf"
            if artifact.export_type == "pdf_report"
            else (
                "text/csv; charset=utf-8"
                if artifact.export_type == "csv_summary"
                else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
        )
        filename = artifact.filename or f"export-{artifact.id}"
        presigned = self._storage.create_presigned_get(
            object_key=artifact.object_key,
            download_filename=filename,
            content_type=mime,
            expires_in=self._settings.presign_get_ttl_seconds,
        )
        return ExportDownloadResponse(
            export_id=artifact.id,
            filename=filename,
            download_url=presigned.url,
            expires_at=presigned.expires_at,
        )

    async def verify_public_pdf(
        self,
        session: AsyncSession,
        *,
        verify_code: str,
    ) -> PublicVerifyResponse:
        """Publicly verify a PDF QR code & HMAC signature without leaking document content."""
        cleaned = verify_code.strip()
        if not cleaned or len(cleaned) > 64:
            return PublicVerifyResponse(valid=False, status="invalid", verify_code=cleaned[:64])

        artifact = await self._repo.get_export_by_verify_code_public(session, verify_code=cleaned)
        if (
            artifact is None
            or not artifact.sha256
            or not artifact.hmac_signature
            or not isinstance(artifact.meta_json, dict)
        ):
            return PublicVerifyResponse(valid=False, status="invalid", verify_code=cleaned)

        exported_at_iso = str(artifact.meta_json.get("exported_at_iso") or "")
        hmac_ok = verify_pdf_hmac(
            secret=self._settings.effective_pdf_qr_hmac_secret(),
            export_id=str(artifact.id),
            pdf_sha256=artifact.sha256,
            exported_at_iso=exported_at_iso,
            expected_signature=artifact.hmac_signature,
        )
        if not hmac_ok:
            return PublicVerifyResponse(valid=False, status="invalid", verify_code=cleaned)

        is_expired = artifact.expires_at <= datetime.now(UTC)
        ai_raw = artifact.meta_json.get("ai_probability")
        sim_raw = artifact.meta_json.get("similarity_score")
        return PublicVerifyResponse(
            valid=not is_expired,
            status="expired" if is_expired else "valid",
            verify_code=cleaned,
            document_ref_short=f"DOC-{str(artifact.resource_id)[:8].upper()}",
            exported_at=artifact.created_at,
            expires_at=artifact.expires_at,
            ai_probability=float(ai_raw) if isinstance(ai_raw, int | float) else None,
            similarity_score=float(sim_raw) if isinstance(sim_raw, int | float) else None,
            pdf_sha256=artifact.sha256,
        )
