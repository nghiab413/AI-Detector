"""Layer 1: Folders, Tags, Documents, Versions, Clipboard & Trash HTTP routes."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.controllers.deps import (
    AccessScope,
    Permission,
    RequestContext,
    get_current_user,
    get_document_controller,
    get_request_context,
    require,
)
from app.controllers.document_controller import DocumentController
from app.models.user import User
from app.schemas.document import (
    ClipboardRequest,
    ClipboardResultOut,
    DocumentOut,
    DocumentSortLiteral,
    DocumentUpdateRequest,
    DocumentUploadInitRequest,
    DocumentUploadInitResponse,
    DocumentUploadSlotOut,
    DocumentVersionCompleteRequest,
    DocumentVersionDownloadOut,
    DocumentVersionInitRequest,
    DocumentVersionListResponse,
    DocumentVersionOut,
    FolderCreateRequest,
    FolderListResponse,
    FolderOut,
    FolderUpdateRequest,
    MediaKindLiteral,
    PaginatedDocuments,
    SubmissionStatusLiteral,
    TagCreateRequest,
    TagListResponse,
    TagOut,
    TrashListResponse,
)
from app.schemas.file import UpdateFileDisclosureRequest

ws_docs_router = APIRouter(prefix="/workspaces/{ws_id}", tags=["documents"])

CurrentUserDep = Annotated[User, Depends(get_current_user)]
DocumentCtrlDep = Annotated[DocumentController, Depends(get_document_controller)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]


# --- Folders ---


@ws_docs_router.get("/folders", response_model=FolderListResponse)
async def list_folders(
    controller: DocumentCtrlDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.FOLDER_READ, workspace_id_param="ws_id")),
    ],
) -> FolderListResponse:
    """List active hierarchical folders inside workspace."""
    return await controller.list_folders(scope=scope)


@ws_docs_router.post(
    "/folders",
    response_model=FolderOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_folder(
    payload: FolderCreateRequest,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.FOLDER_MANAGE, workspace_id_param="ws_id")),
    ],
) -> FolderOut:
    """Create folder inside workspace (Reviewer or Author personal folder)."""
    return await controller.create_folder(scope=scope, actor=current_user, payload=payload, ctx=ctx)


@ws_docs_router.patch("/folders/{folder_id}", response_model=FolderOut)
async def update_folder(
    folder_id: uuid.UUID,
    payload: FolderUpdateRequest,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.FOLDER_MANAGE, workspace_id_param="ws_id")),
    ],
) -> FolderOut:
    """Rename and/or move folder enforcing cycle & max-depth=5 guards."""
    return await controller.update_folder(
        scope=scope,
        actor=current_user,
        folder_id=folder_id,
        payload=payload,
        ctx=ctx,
    )


@ws_docs_router.delete("/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_folder(
    folder_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.FOLDER_MANAGE, workspace_id_param="ws_id")),
    ],
) -> Response:
    """Soft-delete folder subtree & place child documents into Trash."""
    return await controller.delete_folder(
        scope=scope, actor=current_user, folder_id=folder_id, ctx=ctx
    )


# --- Tags ---


@ws_docs_router.get("/tags", response_model=TagListResponse)
async def list_tags(
    controller: DocumentCtrlDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.TAG_READ, workspace_id_param="ws_id")),
    ],
) -> TagListResponse:
    """List workspace colored tags."""
    return await controller.list_tags(scope=scope)


@ws_docs_router.post(
    "/tags",
    response_model=TagOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_tag(
    payload: TagCreateRequest,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.TAG_MANAGE, workspace_id_param="ws_id")),
    ],
) -> TagOut:
    """Create colored tag in workspace (Reviewer/Owner)."""
    return await controller.create_tag(scope=scope, actor=current_user, payload=payload, ctx=ctx)


@ws_docs_router.delete("/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tag(
    tag_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.TAG_MANAGE, workspace_id_param="ws_id")),
    ],
) -> Response:
    """Delete workspace tag cleanly."""
    return await controller.delete_tag(scope=scope, actor=current_user, tag_id=tag_id, ctx=ctx)


# --- Documents Upload, Clipboard, Trash, CRUD & Versions ---


@ws_docs_router.post(
    "/documents/upload-init",
    response_model=DocumentUploadInitResponse,
    status_code=status.HTTP_201_CREATED,
)
async def init_batch_upload(
    payload: DocumentUploadInitRequest,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_CREATE, workspace_id_param="ws_id")),
    ],
) -> DocumentUploadInitResponse:
    """Create 1..20 documents and return bounded presigned RustFS PUT slots."""
    return await controller.init_batch_upload(
        scope=scope, actor=current_user, payload=payload, ctx=ctx
    )


@ws_docs_router.post("/documents/clipboard", response_model=ClipboardResultOut)
async def execute_clipboard(
    payload: ClipboardRequest,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_UPDATE, workspace_id_param="ws_id")),
    ],
) -> ClipboardResultOut:
    """Execute copy (server-side S3 clone) or move across folders in workspace."""
    return await controller.execute_clipboard(
        scope=scope, actor=current_user, payload=payload, ctx=ctx
    )


@ws_docs_router.get("/documents", response_model=PaginatedDocuments)
async def list_documents(
    controller: DocumentCtrlDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_READ, workspace_id_param="ws_id")),
    ],
    q: Annotated[str | None, Query(max_length=160)] = None,
    campaign_id: Annotated[uuid.UUID | None, Query()] = None,
    folder_id: Annotated[str | None, Query(max_length=40)] = None,
    tag_ids: Annotated[list[uuid.UUID] | None, Query()] = None,
    status_filter: Annotated[SubmissionStatusLiteral | None, Query(alias="status")] = None,
    media_kind: Annotated[MediaKindLiteral | None, Query()] = None,
    is_late: Annotated[bool | None, Query()] = None,
    owner_id: Annotated[uuid.UUID | None, Query()] = None,
    has_duplicate: Annotated[bool | None, Query()] = None,
    date_from: Annotated[datetime | None, Query()] = None,
    date_to: Annotated[datetime | None, Query()] = None,
    sort: DocumentSortLiteral = "created_at_desc",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedDocuments:
    """Multi-criteria search & filter documents strictly scoped to caller role."""
    return await controller.list_documents(
        scope=scope,
        q=q,
        campaign_id=campaign_id,
        folder_id_raw=folder_id,
        tag_ids=(tag_ids or [])[:20],
        status_filter=status_filter,
        media_kind=media_kind,
        is_late=is_late,
        owner_id=owner_id,
        has_duplicate=has_duplicate,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort,
        limit=limit,
        offset=offset,
    )


@ws_docs_router.get("/documents/{doc_id}", response_model=DocumentOut)
async def get_document(
    doc_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_READ, workspace_id_param="ws_id")),
    ],
) -> DocumentOut:
    """Fetch document detail (404 anti-IDOR if outside caller scope)."""
    return await controller.get_document(
        scope=scope, actor=current_user, document_id=doc_id, ctx=ctx
    )


@ws_docs_router.patch("/documents/{doc_id}", response_model=DocumentOut)
async def update_document(
    doc_id: uuid.UUID,
    payload: DocumentUpdateRequest,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_UPDATE, workspace_id_param="ws_id")),
    ],
) -> DocumentOut:
    """Rename, move folder, or assign up to 20 tags cleanly."""
    return await controller.update_document(
        scope=scope, actor=current_user, document_id=doc_id, payload=payload, ctx=ctx
    )


@ws_docs_router.delete("/documents/{doc_id}", response_model=DocumentOut)
async def soft_delete_document(
    doc_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_DELETE, workspace_id_param="ws_id")),
    ],
) -> DocumentOut:
    """Soft-delete document into 30-day workspace Trash."""
    return await controller.soft_delete_document(
        scope=scope, actor=current_user, document_id=doc_id, ctx=ctx
    )


@ws_docs_router.get("/documents/{doc_id}/versions", response_model=DocumentVersionListResponse)
async def list_document_versions(
    doc_id: uuid.UUID,
    controller: DocumentCtrlDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_READ, workspace_id_param="ws_id")),
    ],
) -> DocumentVersionListResponse:
    """List upload versions of a document newest-first."""
    return await controller.list_versions(scope=scope, document_id=doc_id)


@ws_docs_router.post(
    "/documents/{doc_id}/versions",
    response_model=DocumentUploadSlotOut,
    status_code=status.HTTP_201_CREATED,
)
async def init_new_document_version(
    doc_id: uuid.UUID,
    payload: DocumentVersionInitRequest,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_CREATE, workspace_id_param="ws_id")),
    ],
) -> DocumentUploadSlotOut:
    """Initialize presigned PUT slot for uploading v2+ on an existing document."""
    return await controller.init_new_version(
        scope=scope, actor=current_user, document_id=doc_id, payload=payload, ctx=ctx
    )


@ws_docs_router.patch(
    "/documents/{doc_id}/versions/{ver_id}/disclosure",
    response_model=DocumentVersionOut,
)
async def update_document_version_disclosure(
    doc_id: uuid.UUID,
    ver_id: uuid.UUID,
    payload: UpdateFileDisclosureRequest,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_CREATE, workspace_id_param="ws_id")),
    ],
) -> DocumentVersionOut:
    """Declare or update AI usage transparency disclosure on an owned document version."""
    return await controller.update_version_disclosure(
        scope=scope,
        actor=current_user,
        document_id=doc_id,
        version_id=ver_id,
        payload=payload,
        ctx=ctx,
    )


@ws_docs_router.post(
    "/documents/{doc_id}/versions/complete",
    response_model=DocumentVersionOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def complete_document_version(
    doc_id: uuid.UUID,
    payload: DocumentVersionCompleteRequest,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_CREATE, workspace_id_param="ws_id")),
    ],
) -> DocumentVersionOut:
    """Confirm version bytes uploaded to RustFS and enqueue worker validation."""
    return await controller.complete_version(
        scope=scope,
        actor=current_user,
        document_id=doc_id,
        version_id=payload.version_id,
        ctx=ctx,
    )


@ws_docs_router.get(
    "/documents/{doc_id}/versions/{vid}/download",
    response_model=DocumentVersionDownloadOut,
)
async def download_document_version(
    doc_id: uuid.UUID,
    vid: uuid.UUID,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_READ, workspace_id_param="ws_id")),
    ],
) -> DocumentVersionDownloadOut:
    """Generate <= 2 minute attachment presigned GET URL."""
    return await controller.get_version_download_url(
        scope=scope,
        actor=current_user,
        document_id=doc_id,
        version_id=vid,
        ctx=ctx,
    )


# --- Trash ---


@ws_docs_router.get("/trash", response_model=TrashListResponse)
async def list_trash(
    controller: DocumentCtrlDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_READ, workspace_id_param="ws_id")),
    ],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> TrashListResponse:
    """List soft-deleted documents in workspace Trash."""
    return await controller.list_trash(scope=scope, limit=limit, offset=offset)


@ws_docs_router.post("/trash/{doc_id}/restore", response_model=DocumentOut)
async def restore_from_trash(
    doc_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_DELETE, workspace_id_param="ws_id")),
    ],
) -> DocumentOut:
    """Restore Trash item cleanly within retention window."""
    return await controller.restore_from_trash(
        scope=scope, actor=current_user, document_id=doc_id, ctx=ctx
    )


@ws_docs_router.delete("/trash/{doc_id}/purge", status_code=status.HTTP_204_NO_CONTENT)
async def purge_from_trash(
    doc_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: DocumentCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.DOCUMENT_PURGE, workspace_id_param="ws_id")),
    ],
) -> Response:
    """Permanently purge Trash document and all RustFS objects."""
    return await controller.purge_from_trash(
        scope=scope, actor=current_user, document_id=doc_id, ctx=ctx
    )
