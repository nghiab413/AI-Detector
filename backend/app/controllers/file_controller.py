"""File management controller owning transaction boundaries and post-commit job enqueue."""

import uuid

from fastapi import Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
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
from app.services.auth import RequestContext
from app.services.files import FileService


class FileController:
    """Orchestrates FileService calls and transaction lifecycle."""

    def __init__(self, *, session: AsyncSession, service: FileService) -> None:
        self._session = session
        self._service = service

    async def presign_upload(
        self, *, user: User, payload: PresignUploadRequest
    ) -> PresignUploadResponse:
        """Issue presigned upload URL and commit pending file metadata."""
        try:
            res = await self._service.presign_upload(self._session, user=user, payload=payload)
            await self._session.commit()
            return res
        except Exception:
            await self._session.rollback()
            raise

    async def complete_upload(
        self, *, user: User, file_id: uuid.UUID, ctx: RequestContext
    ) -> FileOut:
        """Confirm upload, commit state transition (or rejection audit), and enqueue validation."""
        try:
            file_out, should_enqueue = await self._service.complete_upload(
                self._session, user=user, file_id=file_id, ctx=ctx
            )
            await self._session.commit()
        except AppError:
            await self._session.commit()
            raise
        except Exception:
            await self._session.rollback()
            raise

        if should_enqueue:
            await self._service.enqueue_validation(file_out.id)
        return file_out

    async def list_files(
        self,
        *,
        user: User,
        file_status: FileStatus | None = None,
        file_category: FileCategory | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedFiles:
        """List owned files with pagination."""
        return await self._service.list_files(
            self._session,
            user=user,
            file_status=file_status,
            file_category=file_category,
            limit=limit,
            offset=offset,
        )

    async def get_file(self, *, user: User, file_id: uuid.UUID) -> FileOut:
        """Return metadata for a single owned file."""
        return await self._service.get_file(self._session, user=user, file_id=file_id)

    async def get_download_url(self, *, user: User, file_id: uuid.UUID) -> FileDownloadUrlResponse:
        """Issue short-lived presigned download URL."""
        return await self._service.get_download_url(self._session, user=user, file_id=file_id)

    async def update_disclosure(
        self,
        *,
        user: User,
        file_id: uuid.UUID,
        payload: UpdateFileDisclosureRequest,
        ctx: RequestContext,
    ) -> FileOut:
        """Declare or update author AI usage disclosure for an owned file."""
        try:
            res = await self._service.update_disclosure(
                self._session, user=user, file_id=file_id, payload=payload, ctx=ctx
            )
            await self._session.commit()
            return res
        except Exception:
            await self._session.rollback()
            raise

    async def delete_file(self, *, user: User, file_id: uuid.UUID, ctx: RequestContext) -> Response:
        """Delete an owned file, commit DB/audit changes, and return 204."""
        try:
            await self._service.delete_file(self._session, user=user, file_id=file_id, ctx=ctx)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)
