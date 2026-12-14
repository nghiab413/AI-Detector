"""Layer 2: Sharing, PDF+QR/Tabular Exports, API Keys & Webhooks controller."""

import uuid

from fastapi import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.schemas.sharing_export_api import (
    ApiKeyCreateRequest,
    ApiKeyCreateResponse,
    ApiKeyListResponse,
    ExportArtifactOut,
    ExportDownloadResponse,
    PdfExportCreateRequest,
    PublicReportAccessRequest,
    PublicReportResponse,
    PublicVerifyResponse,
    ShareLinkCreateRequest,
    ShareLinkCreateResponse,
    ShareLinkListResponse,
    TabularExportCreateRequest,
    WebhookCreateRequest,
    WebhookCreateResponse,
    WebhookDeliveryListResponse,
    WebhookDeliveryOut,
    WebhookListResponse,
    WebhookOut,
    WebhookUpdateRequest,
)
from app.services.auth import RequestContext
from app.services.developer import DeveloperService
from app.services.exports import ExportService
from app.services.queue import JobQueueService
from app.services.share_links import ShareLinkService


def _apply_public_privacy_headers(response: Response) -> None:
    """Apply strict anti-indexing and no-store cache headers to public report/verify endpoints."""
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Cache-Control"] = "no-store, private"


class SharingExportController:
    """Orchestrate transactions and post-commit worker enqueueing for Phase 12 endpoints."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        share_links: ShareLinkService,
        exports: ExportService,
        developer: DeveloperService,
        queue: JobQueueService | None = None,
    ) -> None:
        self._session = session
        self._share_links = share_links
        self._exports = exports
        self._developer = developer
        self._queue = queue

    # ── Secure Share Links ────────────────────────────────────────────────

    async def create_share_link(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: ShareLinkCreateRequest,
        ctx: RequestContext,
    ) -> ShareLinkCreateResponse:
        try:
            result = await self._share_links.create_share_link(
                self._session,
                scope=scope,
                document_id=document_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
            return result
        except Exception:
            await self._session.rollback()
            raise

    async def list_share_links(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> ShareLinkListResponse:
        return await self._share_links.list_share_links(
            self._session, scope=scope, document_id=document_id
        )

    async def revoke_share_link(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        share_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        try:
            await self._share_links.revoke_share_link(
                self._session,
                scope=scope,
                document_id=document_id,
                link_id=share_id,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

    async def access_public_report(
        self,
        *,
        token: str,
        payload: PublicReportAccessRequest | None,
        ctx: RequestContext,
        response: Response,
    ) -> PublicReportResponse:
        _apply_public_privacy_headers(response)
        try:
            result = await self._share_links.access_public_report(
                self._session,
                raw_token=token,
                password=payload.password if payload is not None else None,
                ctx=ctx,
            )
            await self._session.commit()
            return result
        except Exception:
            await self._session.rollback()
            raise

    # ── PDF+QR & CSV/XLSX Exports ─────────────────────────────────────────

    async def create_pdf_export(
        self,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: PdfExportCreateRequest,
        ctx: RequestContext,
    ) -> ExportArtifactOut:
        try:
            artifact_out, dispatch = await self._exports.create_pdf_export(
                self._session,
                scope=scope,
                document_id=document_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        if self._queue is not None:
            await self._queue.enqueue(
                dispatch.job_type,
                str(dispatch.export_id),
                str(dispatch.job_id),
                queue="default",
                job_id=f"export:{dispatch.export_id}",
            )
        return artifact_out

    async def create_tabular_export(
        self,
        *,
        scope: AccessScope,
        payload: TabularExportCreateRequest,
        ctx: RequestContext,
    ) -> ExportArtifactOut:
        try:
            artifact_out, dispatch = await self._exports.create_tabular_export(
                self._session,
                scope=scope,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        if self._queue is not None:
            await self._queue.enqueue(
                dispatch.job_type,
                str(dispatch.export_id),
                str(dispatch.job_id),
                queue="default",
                job_id=f"export:{dispatch.export_id}",
            )
        return artifact_out

    async def get_export(
        self,
        *,
        scope: AccessScope,
        export_id: uuid.UUID,
    ) -> ExportArtifactOut:
        return await self._exports.get_export(self._session, scope=scope, export_id=export_id)

    async def get_export_download_url(
        self,
        *,
        scope: AccessScope,
        export_id: uuid.UUID,
    ) -> ExportDownloadResponse:
        return await self._exports.get_export_download_url(
            self._session, scope=scope, export_id=export_id
        )

    async def verify_public_pdf(
        self,
        *,
        verify_code: str,
        response: Response,
    ) -> PublicVerifyResponse:
        _apply_public_privacy_headers(response)
        return await self._exports.verify_public_pdf(self._session, verify_code=verify_code)

    # ── Personal API Keys ─────────────────────────────────────────────────

    async def create_api_key(
        self,
        *,
        scope: AccessScope,
        payload: ApiKeyCreateRequest,
        ctx: RequestContext,
    ) -> ApiKeyCreateResponse:
        try:
            result = await self._developer.create_api_key(
                self._session, scope=scope, payload=payload, ctx=ctx
            )
            await self._session.commit()
            return result
        except Exception:
            await self._session.rollback()
            raise

    async def list_api_keys(self, *, scope: AccessScope) -> ApiKeyListResponse:
        return await self._developer.list_api_keys(self._session, scope=scope)

    async def revoke_api_key(
        self,
        *,
        scope: AccessScope,
        key_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        try:
            await self._developer.revoke_api_key(self._session, scope=scope, key_id=key_id, ctx=ctx)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

    # ── Workspace Webhooks ────────────────────────────────────────────────

    async def create_webhook(
        self,
        *,
        scope: AccessScope,
        payload: WebhookCreateRequest,
        ctx: RequestContext,
    ) -> WebhookCreateResponse:
        try:
            result = await self._developer.create_webhook(
                self._session, scope=scope, payload=payload, ctx=ctx
            )
            await self._session.commit()
            return result
        except Exception:
            await self._session.rollback()
            raise

    async def list_webhooks(self, *, scope: AccessScope) -> WebhookListResponse:
        return await self._developer.list_webhooks(self._session, scope=scope)

    async def update_webhook(
        self,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
        payload: WebhookUpdateRequest,
        ctx: RequestContext,
    ) -> WebhookOut:
        try:
            result = await self._developer.update_webhook(
                self._session,
                scope=scope,
                webhook_id=webhook_id,
                payload=payload,
                ctx=ctx,
            )
            await self._session.commit()
            return result
        except Exception:
            await self._session.rollback()
            raise

    async def delete_webhook(
        self,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        try:
            await self._developer.delete_webhook(
                self._session, scope=scope, webhook_id=webhook_id, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

    async def send_test_webhook(
        self,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
        ctx: RequestContext,
    ) -> WebhookDeliveryOut:
        _ = ctx
        try:
            delivery_out, dispatch = await self._developer.send_test_webhook(
                self._session, scope=scope, webhook_id=webhook_id
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        if self._queue is not None:
            await self._queue.enqueue(
                "deliver_webhook_job",
                str(dispatch.delivery_id),
                queue="default",
                job_id=f"whdel:{dispatch.delivery_id}",
            )
        return delivery_out

    async def list_deliveries(
        self,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
    ) -> WebhookDeliveryListResponse:
        return await self._developer.list_deliveries(
            self._session, scope=scope, webhook_id=webhook_id
        )

    async def replay_delivery(
        self,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
        delivery_id: uuid.UUID,
        ctx: RequestContext,
    ) -> WebhookDeliveryOut:
        _ = ctx
        try:
            delivery_out, dispatch = await self._developer.replay_delivery(
                self._session,
                scope=scope,
                webhook_id=webhook_id,
                delivery_id=delivery_id,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        if self._queue is not None:
            await self._queue.enqueue(
                "deliver_webhook_job",
                str(dispatch.delivery_id),
                queue="default",
                job_id=f"whdel:{dispatch.delivery_id}",
            )
        return delivery_out

    def get_public_openapi_spec(self, *, response: Response) -> dict[str, object]:
        response.headers["Cache-Control"] = "public, max-age=300"
        return self._developer.build_public_openapi_spec()
