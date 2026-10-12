"""Webhook management + event fan-out.

``record_event`` writes an immutable ``Event`` row, then creates a ``WebhookDelivery`` for every active
endpoint subscribed to that event type and best-effort enqueues each for delivery. If the broker is briefly
unavailable the rows still exist (``status=pending``) and the ``sweep_due_webhooks`` beat task picks them up.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime

from app.core.errors import QuotaExceededError
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.models.webhook import Event, WebhookDelivery, WebhookEndpoint
from app.schemas.webhook import WebhookEndpointCreate, WebhookEndpointUpdate

logger = get_logger("webhook")


class WebhookService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    # ------------------------------------------------------------------ endpoints
    async def create_endpoint(self, organization_id: uuid.UUID, data: WebhookEndpointCreate) -> WebhookEndpoint:
        sub = await self.uow.subscriptions.get_for_org(organization_id)
        if sub is not None:
            count = await self.uow.webhook_endpoints.count_for_org(organization_id)
            if count >= sub.plan.webhook_endpoints:
                raise QuotaExceededError(
                    f"Webhook endpoint limit reached ({sub.plan.webhook_endpoints})", code="webhook_limit"
                )
        endpoint = WebhookEndpoint(
            organization_id=organization_id,
            url=str(data.url),
            secret=data.secret or f"whsec_{secrets.token_urlsafe(32)}",
            events=data.events or ["*"],
            is_active=True,
        )
        self.uow.webhook_endpoints.add(endpoint)
        self.uow.audit.record(
            action="webhook.create",
            organization_id=organization_id,
            target_type="webhook_endpoint",
            target_id=str(endpoint.id) if endpoint.id else None,
        )
        await self.uow.flush()
        return endpoint

    async def update_endpoint(self, endpoint: WebhookEndpoint, data: WebhookEndpointUpdate) -> WebhookEndpoint:
        if data.url is not None:
            endpoint.url = str(data.url)
        if data.events is not None:
            endpoint.events = data.events
        if data.is_active is not None:
            endpoint.is_active = data.is_active
            if data.is_active:
                endpoint.failure_count = 0
                endpoint.disabled_at = None
        return endpoint

    async def delete_endpoint(self, endpoint: WebhookEndpoint) -> None:
        await self.uow.webhook_endpoints.delete(endpoint)

    async def test_endpoint(self, endpoint: WebhookEndpoint) -> WebhookDelivery:
        event = Event(
            organization_id=endpoint.organization_id,
            type="ping",
            data={"message": "This is a test event from OpenMaytapi"},
        )
        self.uow.events.add(event)
        await self.uow.flush()
        delivery = self._new_delivery(endpoint, event)
        await self.uow.flush()
        self._enqueue(delivery.id)
        return delivery

    # ------------------------------------------------------------------ fan-out
    async def replay_delivery(self, delivery: WebhookDelivery) -> WebhookDelivery:
        """Re-queue a delivery for immediate redelivery (resets attempts). Shared by the API and the AI employee."""
        from datetime import UTC, datetime

        from app.domain.enums import WebhookDeliveryStatus

        delivery.status = WebhookDeliveryStatus.PENDING
        delivery.attempt = 0
        delivery.next_retry_at = datetime.now(UTC)
        await self.uow.commit()
        try:
            from app.workers.tasks.webhooks import deliver_webhook

            deliver_webhook.delay(str(delivery.id))
        except Exception as exc:  # the periodic sweeper picks it up if the broker is unavailable
            logger.warning("webhook_replay_enqueue_failed", delivery_id=str(delivery.id), error=str(exc))
        return delivery

    async def record_event(
        self,
        *,
        organization_id: uuid.UUID,
        event_type: str,
        device_id: uuid.UUID | None = None,
        data: dict,
    ) -> Event:
        event = Event(organization_id=organization_id, device_id=device_id, type=event_type, data=data)
        self.uow.events.add(event)
        await self.uow.flush()

        endpoints = await self.uow.webhook_endpoints.active_for_event(organization_id, event_type)
        delivery_ids: list[uuid.UUID] = []
        for endpoint in endpoints:
            delivery = self._new_delivery(endpoint, event)
            await self.uow.flush()
            delivery_ids.append(delivery.id)

        # Usage metric for observability/billing.
        if endpoints:
            await self.uow.usage.increment(
                organization_id=organization_id,
                day=datetime.now(UTC).date(),
                metric="webhook_deliveries",
                amount=len(endpoints),
            )
        # Enqueue after flush so ids exist; delivery survives even if enqueue fails.
        for did in delivery_ids:
            self._enqueue(did)
        return event

    def _new_delivery(self, endpoint: WebhookEndpoint, event: Event) -> WebhookDelivery:
        delivery = WebhookDelivery(
            organization_id=endpoint.organization_id,
            endpoint_id=endpoint.id,
            event_id=event.id,
            attempt=0,
            max_attempts=8,
            next_retry_at=datetime.now(UTC),
        )
        self.uow.webhook_deliveries.add(delivery)
        return delivery

    def _enqueue(self, delivery_id: uuid.UUID) -> None:
        try:
            from app.workers.tasks.webhooks import deliver_webhook

            deliver_webhook.delay(str(delivery_id))
        except Exception as exc:
            # Broker unavailable — the beat sweeper will retry pending deliveries.
            logger.warning("webhook_enqueue_failed", delivery_id=str(delivery_id), error=str(exc))
