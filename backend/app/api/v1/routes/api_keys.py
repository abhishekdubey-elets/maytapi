"""API key management routes (dashboard JWT only)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status

from app.api.deps import UserPrincipal, get_uow, require_permission
from app.db.uow import UnitOfWork
from app.domain.permissions import Permission
from app.schemas.api_key import ApiKeyCreate, ApiKeyCreated, ApiKeyPublic, ApiKeyUpdate
from app.schemas.common import Message as Ack
from app.services.api_key_service import ApiKeyService

router = APIRouter(prefix="/apikeys", tags=["api-keys"])


@router.get("", response_model=list[ApiKeyPublic])
async def list_keys(
    principal: UserPrincipal = Depends(require_permission(Permission.APIKEYS_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> list[ApiKeyPublic]:
    keys = await ApiKeyService(uow).list(principal.org_id)  # type: ignore[arg-type]
    return [ApiKeyPublic.model_validate(k) for k in keys]


@router.post("", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
async def create_key(
    body: ApiKeyCreate,
    principal: UserPrincipal = Depends(require_permission(Permission.APIKEYS_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> ApiKeyCreated:
    key, secret = await ApiKeyService(uow).create(
        organization_id=principal.org_id,
        actor_user_id=principal.user_id,
        data=body,  # type: ignore[arg-type]
    )
    await uow.commit()
    payload = ApiKeyPublic.model_validate(key).model_dump()
    return ApiKeyCreated(**payload, secret=secret)


@router.post("/{key_id}/rotate", response_model=ApiKeyCreated)
async def rotate_key(
    key_id: uuid.UUID,
    principal: UserPrincipal = Depends(require_permission(Permission.APIKEYS_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> ApiKeyCreated:
    service = ApiKeyService(uow)
    key = await service.get(principal.org_id, key_id)  # type: ignore[arg-type]
    key, secret = await service.rotate(key)
    await uow.commit()
    payload = ApiKeyPublic.model_validate(key).model_dump()
    return ApiKeyCreated(**payload, secret=secret)


@router.patch("/{key_id}", response_model=ApiKeyPublic)
async def update_key(
    key_id: uuid.UUID,
    body: ApiKeyUpdate,
    principal: UserPrincipal = Depends(require_permission(Permission.APIKEYS_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> ApiKeyPublic:
    service = ApiKeyService(uow)
    key = await service.get(principal.org_id, key_id)  # type: ignore[arg-type]
    await service.update(key, body)
    await uow.commit()
    return ApiKeyPublic.model_validate(key)


@router.delete("/{key_id}", response_model=Ack)
async def revoke_key(
    key_id: uuid.UUID,
    principal: UserPrincipal = Depends(require_permission(Permission.APIKEYS_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> Ack:
    service = ApiKeyService(uow)
    key = await service.get(principal.org_id, key_id)  # type: ignore[arg-type]
    await service.revoke(key)
    await uow.commit()
    return Ack(message="API key revoked")


@router.get("/{key_id}/usage")
async def key_usage(
    key_id: uuid.UUID,
    principal: UserPrincipal = Depends(require_permission(Permission.APIKEYS_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> dict:
    key = await ApiKeyService(uow).get(principal.org_id, key_id)  # type: ignore[arg-type]
    return {
        "api_key_id": str(key.id),
        "prefix": key.prefix,
        "last_used_at": key.last_used_at.isoformat() if key.last_used_at else None,
        "created_at": key.created_at.isoformat(),
        "note": "Per-request logs are available under /analytics.",
    }
