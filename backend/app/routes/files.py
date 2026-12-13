"""File management HTTP routes (each endpoint invokes one FileController method)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.controllers.deps import (
    Permission,
    RequestContext,
    get_current_user,
    get_file_controller,
    get_request_context,
    require,
)
from app.controllers.file_controller import FileController
from app.models.user import User
from app.schemas.file import (
    FileCategory,
    FileDownloadUrlResponse,
    FileOut,
    FileStatus,
    PaginatedFiles,
    PresignUploadRequest,
    PresignUploadResponse,
    UpdateFileDisclosureRequest,
)

files_router = APIRouter(prefix="/files", tags=["files"])

CurrentUserDep = Annotated[User, Depends(get_current_user)]
FileControllerDep = Annotated[FileController, Depends(get_file_controller)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]


@files_router.post(
    "/presign-upload",
    response_model=PresignUploadResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Permission.DOCUMENT_CREATE))],
)
async def presign_upload(
    payload: PresignUploadRequest,
    current_user: CurrentUserDep,
    controller: FileControllerDep,
) -> PresignUploadResponse:
    """Issue a short-lived presigned upload URL for a validated file."""
    return await controller.presign_upload(user=current_user, payload=payload)


@files_router.post(
    "/{file_id}/complete",
    response_model=FileOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require(Permission.DOCUMENT_CREATE))],
)
async def complete_upload(
    file_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: FileControllerDep,
    ctx: RequestCtxDep,
) -> FileOut:
    """Confirm upload via HEAD object check and advance file status to uploaded."""
    return await controller.complete_upload(user=current_user, file_id=file_id, ctx=ctx)


@files_router.get(
    "",
    response_model=PaginatedFiles,
    dependencies=[Depends(require(Permission.DOCUMENT_READ))],
)
async def list_files(
    current_user: CurrentUserDep,
    controller: FileControllerDep,
    file_status: Annotated[FileStatus | None, Query(alias="status")] = None,
    file_category: Annotated[FileCategory | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedFiles:
    """List files owned strictly by the authenticated user."""
    return await controller.list_files(
        user=current_user,
        file_status=file_status,
        file_category=file_category,
        limit=limit,
        offset=offset,
    )


@files_router.get(
    "/{file_id}",
    response_model=FileOut,
    dependencies=[Depends(require(Permission.DOCUMENT_READ))],
)
async def get_file(
    file_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: FileControllerDep,
) -> FileOut:
    """Return metadata for a single owned file (404 on IDOR)."""
    return await controller.get_file(user=current_user, file_id=file_id)


@files_router.get(
    "/{file_id}/download-url",
    response_model=FileDownloadUrlResponse,
    dependencies=[Depends(require(Permission.DOCUMENT_READ))],
)
async def get_download_url(
    file_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: FileControllerDep,
) -> FileDownloadUrlResponse:
    """Generate a short-lived presigned attachment download URL for an owned file."""
    return await controller.get_download_url(user=current_user, file_id=file_id)


@files_router.patch(
    "/{file_id}/disclosure",
    response_model=FileOut,
    dependencies=[Depends(require(Permission.DOCUMENT_CREATE))],
)
async def update_file_disclosure(
    file_id: uuid.UUID,
    payload: UpdateFileDisclosureRequest,
    current_user: CurrentUserDep,
    controller: FileControllerDep,
    ctx: RequestCtxDep,
) -> FileOut:
    """Declare or update AI usage transparency disclosure on an owned file (404 on IDOR)."""
    return await controller.update_disclosure(
        user=current_user, file_id=file_id, payload=payload, ctx=ctx
    )


@files_router.delete(
    "/{file_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.DOCUMENT_DELETE))],
)
async def delete_file(
    file_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: FileControllerDep,
    ctx: RequestCtxDep,
) -> Response:
    """Delete an owned file from storage and PostgreSQL."""
    return await controller.delete_file(user=current_user, file_id=file_id, ctx=ctx)
