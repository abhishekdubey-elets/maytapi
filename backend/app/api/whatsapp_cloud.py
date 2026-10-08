"""Meta WhatsApp Cloud API webhook gateway for the AI employee.

GET  /webhooks/whatsapp  - subscription handshake (hub.mode / hub.verify_token / hub.challenge)
POST /webhooks/whatsapp  - events: X-Hub-Signature-256 verified on the raw body, then persist + enqueue, 200 fast.
"""

from __future__ import annotations

import orjson
from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse

from app.api.deps import get_uow
from app.channels.whatsapp_cloud.adapter import get_whatsapp_cloud
from app.core.errors import AppError, AuthenticationError, ValidationAppError
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.services.employee.inbound import accept_inbound, apply_deliveries

router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp-cloud"], include_in_schema=False)
logger = get_logger("whatsapp_cloud.webhook")
MAX_BODY_BYTES = 1_000_000


@router.get("", response_class=PlainTextResponse)
async def verify(request: Request) -> str:
    challenge = get_whatsapp_cloud().verify_subscription(dict(request.query_params))
    if challenge is None:
        raise AppError("Verification failed", code="webhook_verification_failed", status_code=403)
    return challenge


@router.post("")
async def receive(request: Request, uow: UnitOfWork = Depends(get_uow)) -> dict[str, object]:
    adapter = get_whatsapp_cloud()
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        raise AppError("Payload too large", code="payload_too_large", status_code=413)
    if not adapter.verify_signature(request.headers, raw):
        logger.warning("whatsapp_cloud_bad_signature")
        raise AuthenticationError("Invalid signature", code="invalid_signature")
    try:
        payload = orjson.loads(raw)
    except orjson.JSONDecodeError as exc:
        raise ValidationAppError("Invalid JSON", code="invalid_json") from exc
    parsed = adapter.parse_event(payload)
    deliveries = await apply_deliveries(uow, parsed.deliveries) if parsed.deliveries else 0
    accepted, duplicates = await accept_inbound(uow, parsed.messages)
    logger.info("whatsapp_cloud_webhook", accepted=accepted, duplicates=duplicates, deliveries=deliveries)
    # Always 200 for authenticated payloads: non-2xx makes Meta redeliver.
    return {"status": "ok", "accepted": accepted, "duplicates": duplicates}
