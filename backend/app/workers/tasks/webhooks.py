"""Webhook delivery worker: signed POST with exponential backoff and a dead-letter terminal state."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import orjson

from app.core.logging import get_logger
from app.core.security import sign_webhook
from app.db.session import session_scope
from app.domain.enums import WebhookDeliveryStatus
from app.workers.celery_app import celery, run_async

logger = get_logger("webhook_worker")

# Backoff schedule (seconds) indexed by attempt number. After the last, the delivery is dead-lettered.
BACKOFF = [0, 30, 120, 300, 900, 3600, 10800, 21600]


@celery.task(name="webhooks.deliver", bind=True, max_retries=None)
def deliver_webhook(self, delivery_id: str) -> dict:  # noqa: ANN001
    return run_async(_deliver(delivery_id))


@celery.task(name="webhooks.sweep_due")
def sweep_due_webhooks() -> dict:
    return run_async(_sweep())


async def _deliver(delivery_id: str) -> dict:
    async with session_scope() as session:
        from app.db.uow import UnitOfWork

        uow = UnitOfWork(session)
        delivery = await uow.webhook_deliveries.get(uuid.UUID(delivery_id))
        if delivery is None or delivery.status in (
            WebhookDeliveryStatus.DELIVERED, WebhookDeliveryStatus.DEAD
        ):
            return {"skipped": True}

        endpoint = await uow.webhook_endpoints.get(delivery.endpoint_id)
        event = await uow.events.get(delivery.event_id)
        if endpoint is None or event is None:
            delivery.status = WebhookDeliveryStatus.DEAD
            return {"dead": "missing endpoint/event"}

        body = orjson.dumps(
            {
                "id": f"evt_{event.id}",
                "type": event.type,
                "created_at": event.created_at.isoformat(),
                "organization_id": str(event.organization_id),
                "device_id": str(event.device_id) if event.device_id else None,
                "data": event.data,
            }
        )
        signature = sign_webhook(endpoint.secret, body)
        delivery.status = WebhookDeliveryStatus.DELIVERING
        delivery.attempt += 1

        started = datetime.now(UTC)
        ok = False
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    endpoint.url,
                    content=body,
                    headers={
                        "Content-Type": "application/json",
                        "X-OM-Signature": signature,
                        "X-OM-Event": event.type,
                        "User-Agent": "OpenMaytapi-Webhooks/1.0",
                    },
                )
            delivery.response_status = resp.status_code
            delivery.response_body_snippet = resp.text[:500]
            ok = 200 <= resp.status_code < 300
        except httpx.HTTPError as exc:
            delivery.response_body_snippet = f"{type(exc).__name__}: {exc}"[:500]

        delivery.duration_ms = int((datetime.now(UTC) - started).total_seconds() * 1000)

        if ok:
            delivery.status = WebhookDeliveryStatus.DELIVERED
            delivery.delivered_at = datetime.now(UTC)
            delivery.next_retry_at = None
            endpoint.failure_count = 0
            result = {"delivered": True, "status": delivery.response_status}
        elif delivery.attempt >= delivery.max_attempts:
            delivery.status = WebhookDeliveryStatus.DEAD
            delivery.next_retry_at = None
            endpoint.failure_count += 1
            _maybe_disable_endpoint(endpoint)
            logger.warning("webhook_dead_letter", delivery_id=delivery_id, endpoint=endpoint.url)
            result = {"dead": True}
        else:
            delay = BACKOFF[min(delivery.attempt, len(BACKOFF) - 1)]
            delivery.status = WebhookDeliveryStatus.FAILED
            delivery.next_retry_at = datetime.now(UTC) + timedelta(seconds=delay)
            endpoint.failure_count += 1
            deliver_webhook.apply_async((delivery_id,), countdown=delay)
            result = {"retry_in": delay, "attempt": delivery.attempt}

        await session.commit()
        return result


async def _sweep() -> dict:
    """Re-enqueue any deliveries whose retry time has arrived (backstop for lost enqueues)."""
    async with session_scope() as session:
        from app.db.uow import UnitOfWork

        uow = UnitOfWork(session)
        due = await uow.webhook_deliveries.list_due(limit=200)
        for d in due:
            deliver_webhook.delay(str(d.id))
        return {"reenqueued": len(due)}


def _maybe_disable_endpoint(endpoint: object) -> None:
    # Auto-disable an endpoint after sustained failures to stop hammering a dead URL.
    if getattr(endpoint, "failure_count", 0) >= 50:
        endpoint.is_active = False  # type: ignore[attr-defined]
        endpoint.disabled_at = datetime.now(UTC)  # type: ignore[attr-defined]
