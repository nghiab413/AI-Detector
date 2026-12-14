"""Layer 1: HTTP routes for Sharing, PDF+QR/Tabular Exports, API Keys & Webhooks."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.controllers.deps import (
    AccessScope,
    Permission,
    RequestContext,
    get_request_context,
    get_sharing_export_controller,
    require,
)
from app.controllers.sharing_export_controller import SharingExportController
from app.core.policy import public_endpoint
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

router = APIRouter(tags=["sharing-export-developer"])

ControllerDep = Annotated[SharingExportController, Depends(get_sharing_export_controller)]
CtxDep = Annotated[RequestContext, Depends(get_request_context)]


# ── Secure Share Links ────────────────────────────────────────────────────────


@router.post(
    "/documents/{document_id}/share-links",
    response_model=ShareLinkCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_share_link(
    document_id: uuid.UUID,
    payload: ShareLinkCreateRequest,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.SHARE_MANAGE, document_id_param="document_id")),
    ],
    controller: ControllerDep,
    ctx: CtxDep,
) -> ShareLinkCreateResponse:
    """Create a secure public share link (`/r/{token}`) for a document report."""
    return await controller.create_share_link(
        scope=scope, document_id=document_id, payload=payload, ctx=ctx
    )


@router.get(
    "/documents/{document_id}/share-links",
    response_model=ShareLinkListResponse,
)
async def list_share_links(
    document_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.SHARE_MANAGE, document_id_param="document_id")),
    ],
    controller: ControllerDep,
) -> ShareLinkListResponse:
    """List share links for a document (never returning raw tokens or password hashes)."""
    return await controller.list_share_links(scope=scope, document_id=document_id)


@router.delete(
    "/documents/{document_id}/share-links/{share_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def revoke_share_link(
    document_id: uuid.UUID,
    share_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.SHARE_MANAGE, document_id_param="document_id")),
    ],
    controller: ControllerDep,
    ctx: CtxDep,
) -> None:
    """Revoke an active share link immediately."""
    await controller.revoke_share_link(
        scope=scope, document_id=document_id, share_id=share_id, ctx=ctx
    )


@router.get(
    "/public/reports/{token}",
    response_model=PublicReportResponse,
)
@public_endpoint
async def get_public_report(
    token: str,
    response: Response,
    controller: ControllerDep,
    ctx: CtxDep,
) -> PublicReportResponse:
    """Publicly read an allowlisted shared report (or indicate password requirement)."""
    return await controller.access_public_report(
        token=token, payload=None, ctx=ctx, response=response
    )


@router.post(
    "/public/reports/{token}",
    response_model=PublicReportResponse,
)
@public_endpoint
async def unlock_public_report(
    token: str,
    payload: PublicReportAccessRequest,
    response: Response,
    controller: ControllerDep,
    ctx: CtxDep,
) -> PublicReportResponse:
    """Unlock a password-protected shared report via POST body (never URL query)."""
    return await controller.access_public_report(
        token=token, payload=payload, ctx=ctx, response=response
    )


# ── PDF+QR & CSV/XLSX Exports ─────────────────────────────────────────────────


@router.post(
    "/documents/{document_id}/exports/pdf",
    response_model=ExportArtifactOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_pdf_export(
    document_id: uuid.UUID,
    payload: PdfExportCreateRequest,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.EXPORT_CREATE, document_id_param="document_id")),
    ],
    controller: ControllerDep,
    ctx: CtxDep,
) -> ExportArtifactOut:
    """Enqueue an asynchronous PDF+QR report export on `worker-default`."""
    return await controller.create_pdf_export(
        scope=scope, document_id=document_id, payload=payload, ctx=ctx
    )


@router.post(
    "/workspaces/{workspace_id}/exports/tabular",
    response_model=ExportArtifactOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_tabular_export(
    workspace_id: uuid.UUID,
    payload: TabularExportCreateRequest,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.EXPORT_CREATE, workspace_id_param="workspace_id")),
    ],
    controller: ControllerDep,
    ctx: CtxDep,
) -> ExportArtifactOut:
    """Enqueue an asynchronous formula-safe CSV (UTF-8 BOM) or XLSX export."""
    _ = workspace_id
    return await controller.create_tabular_export(scope=scope, payload=payload, ctx=ctx)


@router.get(
    "/exports/{export_id}",
    response_model=ExportArtifactOut,
)
async def get_export(
    export_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.EXPORT_CREATE, export_id_param="export_id")),
    ],
    controller: ControllerDep,
) -> ExportArtifactOut:
    """Poll export artifact status & metadata."""
    return await controller.get_export(scope=scope, export_id=export_id)


@router.get(
    "/exports/{export_id}/download",
    response_model=ExportDownloadResponse,
)
async def download_export(
    export_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.EXPORT_CREATE, export_id_param="export_id")),
    ],
    controller: ControllerDep,
) -> ExportDownloadResponse:
    """Issue a short-lived RustFS presigned GET attachment URL for a completed export."""
    return await controller.get_export_download_url(scope=scope, export_id=export_id)


@router.get(
    "/public/verify/{verify_code}",
    response_model=PublicVerifyResponse,
)
@public_endpoint
async def verify_public_pdf(
    verify_code: str,
    response: Response,
    controller: ControllerDep,
) -> PublicVerifyResponse:
    """Verify authenticity and integrity of an exported PDF report via its QR code."""
    return await controller.verify_public_pdf(verify_code=verify_code, response=response)


# ── Personal API Keys ─────────────────────────────────────────────────────────


@router.post(
    "/api-keys",
    response_model=ApiKeyCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_api_key(
    payload: ApiKeyCreateRequest,
    scope: Annotated[AccessScope, Depends(require(Permission.API_KEY_MANAGE))],
    controller: ControllerDep,
    ctx: CtxDep,
) -> ApiKeyCreateResponse:
    """Create a personal `ak_...` API key (secret returned once)."""
    return await controller.create_api_key(scope=scope, payload=payload, ctx=ctx)


@router.get(
    "/api-keys",
    response_model=ApiKeyListResponse,
)
async def list_api_keys(
    scope: Annotated[AccessScope, Depends(require(Permission.API_KEY_MANAGE))],
    controller: ControllerDep,
) -> ApiKeyListResponse:
    """List personal API keys (prefix and metadata only)."""
    return await controller.list_api_keys(scope=scope)


@router.delete(
    "/api-keys/{key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def revoke_api_key(
    key_id: uuid.UUID,
    scope: Annotated[AccessScope, Depends(require(Permission.API_KEY_MANAGE))],
    controller: ControllerDep,
    ctx: CtxDep,
) -> None:
    """Revoke a personal API key immediately."""
    await controller.revoke_api_key(scope=scope, key_id=key_id, ctx=ctx)


# ── Workspace Webhooks ────────────────────────────────────────────────────────


@router.post(
    "/workspaces/{workspace_id}/webhooks",
    response_model=WebhookCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_webhook(
    workspace_id: uuid.UUID,
    payload: WebhookCreateRequest,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WEBHOOK_MANAGE, workspace_id_param="workspace_id")),
    ],
    controller: ControllerDep,
    ctx: CtxDep,
) -> WebhookCreateResponse:
    """Register an SSRF-validated HTTPS:443 webhook (HMAC signing secret returned once)."""
    _ = workspace_id
    return await controller.create_webhook(scope=scope, payload=payload, ctx=ctx)


@router.get(
    "/workspaces/{workspace_id}/webhooks",
    response_model=WebhookListResponse,
)
async def list_webhooks(
    workspace_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WEBHOOK_MANAGE, workspace_id_param="workspace_id")),
    ],
    controller: ControllerDep,
) -> WebhookListResponse:
    """List configured webhooks in a workspace."""
    _ = workspace_id
    return await controller.list_webhooks(scope=scope)


@router.patch(
    "/workspaces/{workspace_id}/webhooks/{webhook_id}",
    response_model=WebhookOut,
)
async def update_webhook(
    workspace_id: uuid.UUID,
    webhook_id: uuid.UUID,
    payload: WebhookUpdateRequest,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WEBHOOK_MANAGE, workspace_id_param="workspace_id")),
    ],
    controller: ControllerDep,
    ctx: CtxDep,
) -> WebhookOut:
    """Update webhook URL (re-validated for SSRF), events, or active state."""
    _ = workspace_id
    return await controller.update_webhook(
        scope=scope, webhook_id=webhook_id, payload=payload, ctx=ctx
    )


@router.delete(
    "/workspaces/{workspace_id}/webhooks/{webhook_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_webhook(
    workspace_id: uuid.UUID,
    webhook_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WEBHOOK_MANAGE, workspace_id_param="workspace_id")),
    ],
    controller: ControllerDep,
    ctx: CtxDep,
) -> None:
    """Delete a webhook and its delivery logs."""
    _ = workspace_id
    await controller.delete_webhook(scope=scope, webhook_id=webhook_id, ctx=ctx)


@router.post(
    "/workspaces/{workspace_id}/webhooks/{webhook_id}/test",
    response_model=WebhookDeliveryOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def test_webhook(
    workspace_id: uuid.UUID,
    webhook_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WEBHOOK_MANAGE, workspace_id_param="workspace_id")),
    ],
    controller: ControllerDep,
    ctx: CtxDep,
) -> WebhookDeliveryOut:
    """Enqueue a `webhook.test` ping delivery on `worker-default`."""
    _ = workspace_id
    return await controller.send_test_webhook(scope=scope, webhook_id=webhook_id, ctx=ctx)


@router.get(
    "/workspaces/{workspace_id}/webhooks/{webhook_id}/deliveries",
    response_model=WebhookDeliveryListResponse,
)
async def list_webhook_deliveries(
    workspace_id: uuid.UUID,
    webhook_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WEBHOOK_MANAGE, workspace_id_param="workspace_id")),
    ],
    controller: ControllerDep,
) -> WebhookDeliveryListResponse:
    """List recent webhook delivery attempts."""
    _ = workspace_id
    return await controller.list_deliveries(scope=scope, webhook_id=webhook_id)


@router.post(
    "/workspaces/{workspace_id}/webhooks/{webhook_id}/deliveries/{delivery_id}/replay",
    response_model=WebhookDeliveryOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def replay_webhook_delivery(
    workspace_id: uuid.UUID,
    webhook_id: uuid.UUID,
    delivery_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WEBHOOK_MANAGE, workspace_id_param="workspace_id")),
    ],
    controller: ControllerDep,
    ctx: CtxDep,
) -> WebhookDeliveryOut:
    """Replay a previous webhook delivery attempt on `worker-default`."""
    _ = workspace_id
    return await controller.replay_delivery(
        scope=scope, webhook_id=webhook_id, delivery_id=delivery_id, ctx=ctx
    )


# ── Public Developer OpenAPI JSON ─────────────────────────────────────────────


@router.get(
    "/developer/openapi.json",
    response_model=dict[str, object],
)
@public_endpoint
async def get_developer_openapi(
    response: Response,
    controller: ControllerDep,
) -> dict[str, object]:
    """Return the curated public v1 OpenAPI 3.1 specification for API integrators."""
    return controller.get_public_openapi_spec(response=response)
