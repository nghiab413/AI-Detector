"""File management HTTP router (thin HTTP layer, zero business logic)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_file_service, get_request_context
from app.db.session import get_db_session
from app.models.user import User
from app.schemas.file import (
    FileCategory,
    FileDownloadUrlResponse,
    FileOut,
    FileStatus,
    PaginatedFiles,
    PresignUploadRequest,
    PresignUploadResponse,
)
from app.services.auth import RequestContext
from app.services.files import FileService

files_router = APIRouter(prefix="/files", tags=["files"])

DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]
FileServiceDep = Annotated[FileService, Depends(get_file_service)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]


@files_router.post(
    "/presign-upload",
    response_model=PresignUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def presign_upload(
    payload: PresignUploadRequest,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    file_service: FileServiceDep,
) -> PresignUploadResponse:
    """Issue a short-lived presigned upload URL for a validated file."""
    return await file_service.presign_upload(session, user=current_user, payload=payload)


@files_router.post(
    "/{file_id}/complete",
    response_model=FileOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def complete_upload(
    file_id: uuid.UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    file_service: FileServiceDep,
    ctx: RequestCtxDep,
) -> FileOut:
    """Confirm upload via HEAD object check and advance file status to uploaded."""
    return await file_service.complete_upload(session, user=current_user, file_id=file_id, ctx=ctx)


@files_router.get("", response_model=PaginatedFiles)
async def list_files(
    current_user: CurrentUserDep,
    session: DbSessionDep,
    file_service: FileServiceDep,
    file_status: Annotated[FileStatus | None, Query(alias="status")] = None,
    file_category: Annotated[FileCategory | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedFiles:
    """List files owned strictly by the authenticated user."""
    return await file_service.list_files(
        session,
        user=current_user,
        file_status=file_status,
        file_category=file_category,
        limit=limit,
        offset=offset,
    )


@files_router.get("/{file_id}", response_model=FileOut)
async def get_file(
    file_id: uuid.UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    file_service: FileServiceDep,
) -> FileOut:
    """Return metadata for a single owned file (404 on IDOR)."""
    return await file_service.get_file(session, user=current_user, file_id=file_id)


@files_router.get("/{file_id}/download-url", response_model=FileDownloadUrlResponse)
async def get_download_url(
    file_id: uuid.UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    file_service: FileServiceDep,
) -> FileDownloadUrlResponse:
    """Generate a short-lived presigned attachment download URL for an owned file."""
    return await file_service.get_download_url(session, user=current_user, file_id=file_id)


@files_router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(
    file_id: uuid.UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    file_service: FileServiceDep,
    ctx: RequestCtxDep,
) -> Response:
    """Delete an owned file from storage and PostgreSQL."""
    await file_service.delete_file(session, user=current_user, file_id=file_id, ctx=ctx)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
