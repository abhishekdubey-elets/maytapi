"""Bulk messaging job routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from pydantic import ValidationError

from app.api.deps import OrgContext, get_uow, require_any
from app.core.errors import ValidationAppError
from app.db.uow import UnitOfWork
from app.domain.permissions import Permission
from app.schemas.bulk import (
    BulkJobCreate,
    BulkJobItemPublic,
    BulkJobPublic,
    BulkTemplate,
    CsvValidationResult,
)
from app.schemas.common import Page
from app.schemas.message import MediaInput
from app.services.bulk_service import BulkService

router = APIRouter(prefix="/bulk", tags=["bulk"])

_READ = require_any(Permission.BULK_READ)
_WRITE = require_any(Permission.BULK_WRITE)


@router.post("/jobs", response_model=BulkJobPublic, status_code=status.HTTP_201_CREATED)
async def create_job(
    body: BulkJobCreate, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> BulkJobPublic:
    job = await BulkService(uow).create_job(organization_id=ctx.org_id, actor_user_id=ctx.actor_user_id, data=body)
    return _to_public(job)


@router.post("/jobs/csv", response_model=BulkJobPublic, status_code=status.HTTP_201_CREATED)
async def create_job_from_csv(
    device_id: uuid.UUID = Form(...),
    name: str = Form(...),
    # Optional so a media-only send (e.g. an image with no caption) is possible; BulkTemplate
    # enforces "text or media" rather than this endpoint.
    template_text: str = Form(default=""),
    rate_per_min: int = Form(default=12),
    media_id: uuid.UUID | None = Form(default=None),
    media_url: str | None = Form(default=None),
    media_type: str | None = Form(default=None),
    media_filename: str | None = Form(default=None),
    file: UploadFile = File(...),
    ctx: OrgContext = Depends(_WRITE),
    uow: UnitOfWork = Depends(get_uow),
) -> BulkJobPublic:
    recipients, validation = BulkService.parse_csv(await file.read())
    if not validation.valid:
        raise ValidationAppError("CSV validation failed", code="csv_invalid", details=validation.model_dump())

    media = None
    if media_id is not None or media_url:
        media = MediaInput(media_id=media_id, url=media_url or None, filename=media_filename)

    try:
        template = BulkTemplate(
            text=template_text or None,
            media=media,
            media_type=media_type,  # type: ignore[arg-type]
            filename=media_filename,
        )
    except ValidationError as exc:
        raise ValidationAppError(str(exc.errors()[0].get("msg", "Invalid template")), code="template_invalid") from exc

    data = BulkJobCreate(
        device_id=device_id,
        name=name,
        template=template,
        rate_per_min=rate_per_min,
        recipients=recipients,
    )
    job = await BulkService(uow).create_job(organization_id=ctx.org_id, actor_user_id=ctx.actor_user_id, data=data)
    return _to_public(job)


@router.post("/validate-csv", response_model=CsvValidationResult)
async def validate_csv(file: UploadFile = File(...), ctx: OrgContext = Depends(_WRITE)) -> CsvValidationResult:
    _recipients, validation = BulkService.parse_csv(await file.read())
    return validation


@router.get("/jobs", response_model=list[BulkJobPublic])
async def list_jobs(ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)) -> list[BulkJobPublic]:
    jobs = await BulkService(uow).list_jobs(ctx.org_id)
    return [_to_public(j) for j in jobs]


@router.get("/jobs/{job_id}", response_model=BulkJobPublic)
async def get_job(
    job_id: uuid.UUID, ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)
) -> BulkJobPublic:
    job = await BulkService(uow).get_job(ctx.org_id, job_id)
    return _to_public(job)


@router.post("/jobs/{job_id}/pause", response_model=BulkJobPublic)
async def pause_job(
    job_id: uuid.UUID, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> BulkJobPublic:
    service = BulkService(uow)
    job = await service.pause(await service.get_job(ctx.org_id, job_id))
    return _to_public(job)


@router.post("/jobs/{job_id}/resume", response_model=BulkJobPublic)
async def resume_job(
    job_id: uuid.UUID, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> BulkJobPublic:
    service = BulkService(uow)
    job = await service.resume(await service.get_job(ctx.org_id, job_id))
    return _to_public(job)


@router.post("/jobs/{job_id}/cancel", response_model=BulkJobPublic)
async def cancel_job(
    job_id: uuid.UUID, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> BulkJobPublic:
    service = BulkService(uow)
    job = await service.cancel(await service.get_job(ctx.org_id, job_id))
    return _to_public(job)


@router.get("/jobs/{job_id}/items", response_model=Page[BulkJobItemPublic])
async def list_items(
    job_id: uuid.UUID,
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
    limit: int = Query(default=100, ge=1, le=500),
    cursor: str | None = None,
) -> Page[BulkJobItemPublic]:
    await BulkService(uow).get_job(ctx.org_id, job_id)  # ensures tenant ownership
    result = await BulkService(uow).list_items(job_id, limit=limit, cursor=cursor)
    return Page(
        data=[BulkJobItemPublic.model_validate(i) for i in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )


def _to_public(job) -> BulkJobPublic:
    data = BulkJobPublic.model_validate(job)
    return data.model_copy(update={"progress_pct": job.progress_pct})
