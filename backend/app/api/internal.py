"""Internal control-plane endpoints called by the WhatsApp bridge.

Authenticated with the shared ``OPENMAYTAPI_BRIDGE_INTERNAL_TOKEN`` (put mTLS in front in production). Mounted
at the app root as ``/internal/bridge/*`` per docs/BRIDGE_PROTOCOL.md.
"""

from __future__ import annotations

import base64
import binascii
import uuid

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel

from app.api.deps import get_uow
from app.core.config import settings
from app.core.errors import AuthenticationError, NotFoundError, ValidationAppError
from app.core.security import constant_time_equals
from app.db.uow import UnitOfWork
from app.infra.bridge.schemas import BridgeEvent
from app.infra.storage import get_storage
from app.infra.storage.base import build_object_key
from app.schemas.common import Message as Ack
from app.services.device_service import DeviceService
from app.services.event_ingest import handle_bridge_event

router = APIRouter(prefix="/internal/bridge", tags=["internal"], include_in_schema=False)


async def verify_bridge_token(authorization: str = Header(default="")) -> None:
    token = authorization.removeprefix("Bearer ").strip()
    if not token or not constant_time_equals(token, settings.bridge_internal_token):
        raise AuthenticationError("Invalid bridge token", code="bridge_unauthorized")


class HeartbeatIn(BaseModel):
    device_id: uuid.UUID


class MediaIn(BaseModel):
    device_id: uuid.UUID
    mime: str = "application/octet-stream"
    filename: str | None = None
    data_base64: str


@router.post("/events", response_model=Ack, dependencies=[Depends(verify_bridge_token)])
async def ingest_event(event: BridgeEvent, uow: UnitOfWork = Depends(get_uow)) -> Ack:
    await handle_bridge_event(uow, event)
    return Ack(message="ok")


@router.post("/events/batch", response_model=Ack, dependencies=[Depends(verify_bridge_token)])
async def ingest_events(events: list[BridgeEvent], uow: UnitOfWork = Depends(get_uow)) -> Ack:
    for event in events:
        await handle_bridge_event(uow, event)
    return Ack(message="ok", ok=True)


@router.post("/heartbeat", response_model=Ack, dependencies=[Depends(verify_bridge_token)])
async def heartbeat(body: HeartbeatIn, uow: UnitOfWork = Depends(get_uow)) -> Ack:
    """Lightweight liveness ping — updates last-seen without firing webhooks (keeps the reaper away)."""
    device = await uow.devices.get(body.device_id)
    if device is not None:
        await DeviceService(uow).heartbeat(device)
        await uow.commit()
    return Ack(message="ok")


@router.post("/media", dependencies=[Depends(verify_bridge_token)])
async def store_media(body: MediaIn, uow: UnitOfWork = Depends(get_uow)) -> dict:
    """Store inbound media bytes the bridge downloaded; returns a storage key for the message.received event."""
    device = await uow.devices.get(body.device_id)
    if device is None:
        raise NotFoundError("Device not found")
    try:
        raw = base64.b64decode(body.data_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationAppError("Invalid base64 media", code="media_invalid") from exc
    key = build_object_key(device.organization_id, device.id, body.filename or "media.bin")
    stored = await get_storage().put(key, raw, content_type=body.mime)
    return {"storage_key": key, "size": stored.size_bytes, "sha256": stored.sha256, "mime": body.mime}
