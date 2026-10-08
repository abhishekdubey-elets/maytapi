"""Device management routes (accepts dashboard JWT or API key)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status

from app.api.deps import OrgContext, get_uow, require_any
from app.db.uow import UnitOfWork
from app.domain.permissions import Permission
from app.schemas.common import Message
from app.schemas.device import DeviceCreate, DevicePublic, DeviceStatusResponse, DeviceUpdate, QrResponse
from app.services.device_service import DeviceService

router = APIRouter(prefix="/devices", tags=["devices"])


@router.get("", response_model=list[DevicePublic])
async def list_devices(
    ctx: OrgContext = Depends(require_any(Permission.DEVICES_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> list[DevicePublic]:
    devices = await uow.devices.list_for_org(ctx.org_id)
    return [DevicePublic.model_validate(d) for d in devices]


@router.post("", response_model=DevicePublic, status_code=status.HTTP_201_CREATED)
async def create_device(
    body: DeviceCreate,
    ctx: OrgContext = Depends(require_any(Permission.DEVICES_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> DevicePublic:
    device = await DeviceService(uow).create(
        organization_id=ctx.org_id, name=body.name, actor_user_id=ctx.actor_user_id, mirror_chats=body.mirror_chats
    )
    return DevicePublic.model_validate(device)


@router.get("/{device_id}", response_model=DevicePublic)
async def get_device(
    device_id: uuid.UUID,
    ctx: OrgContext = Depends(require_any(Permission.DEVICES_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> DevicePublic:
    device = await uow.devices.get_for_org_or_404(device_id, ctx.org_id)
    return DevicePublic.model_validate(device)


@router.patch("/{device_id}", response_model=DevicePublic)
async def update_device(
    device_id: uuid.UUID,
    body: DeviceUpdate,
    ctx: OrgContext = Depends(require_any(Permission.DEVICES_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> DevicePublic:
    device = await uow.devices.get_for_org_or_404(device_id, ctx.org_id)
    if body.name is not None:
        device.name = body.name
    if body.sync_phone_messages is not None:
        device.meta = {**(device.meta or {}), "sync_phone_messages": body.sync_phone_messages}
        uow.audit.record(
            action="device.sync_phone_messages.updated",
            organization_id=ctx.org_id,
            actor_user_id=ctx.actor_user_id,
            target_type="device",
            target_id=str(device.id),
            metadata={"enabled": body.sync_phone_messages},
        )
    await uow.commit()
    return DevicePublic.model_validate(device)


@router.delete("/{device_id}", response_model=Message)
async def delete_device(
    device_id: uuid.UUID,
    ctx: OrgContext = Depends(require_any(Permission.DEVICES_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> Message:
    device = await uow.devices.get_for_org_or_404(device_id, ctx.org_id)
    await DeviceService(uow).delete(
        device, actor_user_id=ctx.actor_user_id, via="api_key" if ctx.api_key_id else "dashboard"
    )
    return Message(message="Device deleted")


@router.get("/{device_id}/qr", response_model=QrResponse)
async def get_qr(
    device_id: uuid.UUID,
    ctx: OrgContext = Depends(require_any(Permission.DEVICES_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> QrResponse:
    device = await uow.devices.get_for_org_or_404(device_id, ctx.org_id)
    return await DeviceService(uow).get_qr(device)


@router.post("/{device_id}/reconnect", response_model=Message)
async def reconnect(
    device_id: uuid.UUID,
    ctx: OrgContext = Depends(require_any(Permission.DEVICES_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> Message:
    device = await uow.devices.get_for_org_or_404(device_id, ctx.org_id)
    await DeviceService(uow).reconnect(
        device, actor_user_id=ctx.actor_user_id, via="api_key" if ctx.api_key_id else "dashboard"
    )
    return Message(message="Reconnecting")


@router.post("/{device_id}/logout", response_model=Message)
async def logout_device(
    device_id: uuid.UUID,
    ctx: OrgContext = Depends(require_any(Permission.DEVICES_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> Message:
    device = await uow.devices.get_for_org_or_404(device_id, ctx.org_id)
    await DeviceService(uow).logout(
        device, actor_user_id=ctx.actor_user_id, via="api_key" if ctx.api_key_id else "dashboard"
    )
    return Message(message="Logged out")


@router.get("/{device_id}/status", response_model=DeviceStatusResponse)
async def device_status(
    device_id: uuid.UUID,
    ctx: OrgContext = Depends(require_any(Permission.DEVICES_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> DeviceStatusResponse:
    device = await uow.devices.get_for_org_or_404(device_id, ctx.org_id)
    return DeviceStatusResponse(
        device_id=device.id, status=device.status, phone=device.phone_number, last_seen_at=device.last_seen_at
    )
