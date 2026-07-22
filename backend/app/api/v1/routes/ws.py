"""Dashboard realtime WebSocket.

Clients connect to ``/api/v1/ws/devices?token=<access_jwt>&org_id=<uuid>``. The socket authenticates the
JWT, verifies org membership, then relays every event published to that org's Redis channel
(``om:ws:org:{org_id}``) — QR frames, connection changes, inbound messages — to the browser.
"""

from __future__ import annotations

import uuid

import jwt
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.core.logging import get_logger
from app.core.security import decode_token
from app.db.uow import UnitOfWork
from app.domain.enums import MembershipStatus
from app.infra.redis import get_redis
from app.services.event_ingest import WS_ORG_CHANNEL

router = APIRouter(tags=["realtime"])
logger = get_logger("ws")


@router.websocket("/ws/devices")
async def ws_devices(
    websocket: WebSocket,
    token: str = Query(...),
    org_id: uuid.UUID = Query(...),
) -> None:
    # --- authenticate before accepting ---
    try:
        payload = decode_token(token, expected_type="access")
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        await websocket.close(code=4401)
        return

    async with UnitOfWork() as uow:
        membership = await uow.memberships.get_for_user_org(user_id, org_id)
        if membership is None or membership.status != MembershipStatus.ACTIVE:
            await websocket.close(code=4403)
            return

    await websocket.accept()
    pubsub = get_redis().pubsub()
    channel = WS_ORG_CHANNEL.format(org_id=org_id)
    await pubsub.subscribe(channel)
    await websocket.send_json({"type": "connected", "org_id": str(org_id)})

    try:
        async for message in pubsub.listen():
            if message is None or message.get("type") != "message":
                continue
            data = message.get("data")
            if data:
                await websocket.send_text(data if isinstance(data, str) else data.decode())
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.debug("ws_error", error=str(exc))
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.aclose()
