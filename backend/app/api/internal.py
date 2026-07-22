"""Internal control-plane endpoints called by the WhatsApp bridge.

Authenticated with the shared ``OPENMAYTAPI_BRIDGE_INTERNAL_TOKEN`` (put mTLS in front in production). Mounted
at the app root as ``/internal/bridge/*`` per docs/BRIDGE_PROTOCOL.md.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header

from app.core.errors import AuthenticationError
from app.core.security import constant_time_equals
from app.api.deps import get_uow
from app.core.config import settings
from app.db.uow import UnitOfWork
from app.infra.bridge.schemas import BridgeEvent
from app.schemas.common import Message as Ack
from app.services.event_ingest import handle_bridge_event

router = APIRouter(prefix="/internal/bridge", tags=["internal"], include_in_schema=False)


async def verify_bridge_token(authorization: str = Header(default="")) -> None:
    token = authorization.removeprefix("Bearer ").strip()
    if not token or not constant_time_equals(token, settings.bridge_internal_token):
        raise AuthenticationError("Invalid bridge token", code="bridge_unauthorized")


@router.post("/events", response_model=Ack, dependencies=[Depends(verify_bridge_token)])
async def ingest_event(event: BridgeEvent, uow: UnitOfWork = Depends(get_uow)) -> Ack:
    await handle_bridge_event(uow, event)
    return Ack(message="ok")


@router.post("/events/batch", response_model=Ack, dependencies=[Depends(verify_bridge_token)])
async def ingest_events(events: list[BridgeEvent], uow: UnitOfWork = Depends(get_uow)) -> Ack:
    for event in events:
        await handle_bridge_event(uow, event)
    return Ack(message="ok", ok=True)
