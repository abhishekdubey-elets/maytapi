"""Media upload/download routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel

from app.api.deps import OrgContext, get_uow, require_any
from app.core.config import settings
from app.core.errors import NotFoundError
from app.db.uow import UnitOfWork
from app.domain.enums import MediaStatus
from app.domain.permissions import Permission
from app.infra.storage import get_storage
from app.infra.storage.base import build_object_key
from app.models.message import Media
from app.schemas.common import Page
from app.schemas.message import MediaPublic

router = APIRouter(prefix="/media", tags=["media"])

MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MiB


class MediaUploaded(BaseModel):
    media_id: uuid.UUID
    mime: str
    size: int
    sha256: str
    filename: str | None = None


@router.post("", response_model=MediaUploaded)
async def upload_media(
    file: UploadFile = File(...),
    ctx: OrgContext = Depends(require_any(Permission.MEDIA_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> MediaUploaded:
    from app.core.errors import ValidationAppError

    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValidationAppError("File exceeds the 100 MiB limit", code="file_too_large")

    storage = get_storage()
    key = build_object_key(ctx.org_id, None, file.filename or "upload.bin")
    content_type = file.content_type or "application/octet-stream"
    stored = await storage.put(key, data, content_type=content_type)

    media = Media(
        organization_id=ctx.org_id,
        storage_key=key,
        mime_type=content_type,
        size_bytes=stored.size_bytes,
        sha256=stored.sha256,
        filename=file.filename,
        status=MediaStatus.STORED,
    )
    uow.media.add(media)
    await uow.commit()
    return MediaUploaded(
        media_id=media.id,
        mime=content_type,
        size=stored.size_bytes,
        sha256=stored.sha256,
        filename=file.filename,
    )


@router.get("", response_model=Page[MediaPublic])
async def list_media(
    ctx: OrgContext = Depends(require_any(Permission.MEDIA_READ)),
    uow: UnitOfWork = Depends(get_uow),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
    mime_prefix: str | None = Query(default=None, description="e.g. 'image/' or 'video/'"),
) -> Page[MediaPublic]:
    """The organization's media library (uploaded + received), newest first."""
    result = await uow.media.paginate(ctx.org_id, limit=limit, cursor=cursor, mime_prefix=mime_prefix)
    return Page(
        data=[MediaPublic.model_validate(m) for m in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )


@router.get("/{media_id}", response_model=MediaPublic)
async def get_media(
    media_id: uuid.UUID,
    ctx: OrgContext = Depends(require_any(Permission.MEDIA_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> MediaPublic:
    media = await uow.media.get_for_org_or_404(media_id, ctx.org_id)
    return MediaPublic.model_validate(media)


@router.get("/{media_id}/download")
async def download_media(
    media_id: uuid.UUID,
    ctx: OrgContext = Depends(require_any(Permission.MEDIA_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> RedirectResponse:
    media = await uow.media.get_for_org_or_404(media_id, ctx.org_id)
    url = await get_storage().presigned_get_url(media.storage_key, expires=settings.signed_url_ttl_seconds)
    return RedirectResponse(url=url, status_code=307)


@router.get("/raw/{key:path}", include_in_schema=False)
async def raw_media(key: str) -> Response:
    """Serve local-storage bytes (dev backend only; the presigned URL points here)."""
    if settings.storage_backend != "local":
        raise NotFoundError("Not found")
    data = await get_storage().get(key)
    return Response(content=data, media_type="application/octet-stream")
