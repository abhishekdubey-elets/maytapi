"""Webhook endpoint + delivery routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import OrgContext, get_uow, require_any
from app.db.uow import UnitOfWork
from app.domain.permissions import Permission
from app.schemas.common import Message as Ack
from app.schemas.common import Page
from app.schemas.webhook import (
    WebhookDeliveryPublic,
    WebhookEndpointCreate,
    WebhookEndpointCreated,
    WebhookEndpointPublic,
    WebhookEndpointUpdate,
)
from app.services.webhook_service import WebhookService

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

_READ = require_any(Permission.WEBHOOKS_READ)
_WRITE = require_any(Permission.WEBHOOKS_WRITE)


@router.get("/endpoints", response_model=list[WebhookEndpointPublic])
async def list_endpoints(
    ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)
) -> list[WebhookEndpointPublic]:
    endpoints = await uow.webhook_endpoints.list_for_org(ctx.org_id)
    return [WebhookEndpointPublic.model_validate(e) for e in endpoints]


@router.post("/endpoints", response_model=WebhookEndpointCreated, status_code=status.HTTP_201_CREATED)
async def create_endpoint(
    body: WebhookEndpointCreate, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> WebhookEndpointCreated:
    endpoint = await WebhookService(uow).create_endpoint(ctx.org_id, body)
    await uow.commit()
    return WebhookEndpointCreated.model_validate(endpoint)


@router.patch("/endpoints/{endpoint_id}", response_model=WebhookEndpointPublic)
async def update_endpoint(
    endpoint_id: uuid.UUID,
    body: WebhookEndpointUpdate,
    ctx: OrgContext = Depends(_WRITE),
    uow: UnitOfWork = Depends(get_uow),
) -> WebhookEndpointPublic:
    endpoint = await uow.webhook_endpoints.get_for_org_or_404(endpoint_id, ctx.org_id)
    await WebhookService(uow).update_endpoint(endpoint, body)
    await uow.commit()
    return WebhookEndpointPublic.model_validate(endpoint)


@router.delete("/endpoints/{endpoint_id}", response_model=Ack)
async def delete_endpoint(
    endpoint_id: uuid.UUID, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> Ack:
    endpoint = await uow.webhook_endpoints.get_for_org_or_404(endpoint_id, ctx.org_id)
    await WebhookService(uow).delete_endpoint(endpoint)
    await uow.commit()
    return Ack(message="Endpoint deleted")


@router.post("/endpoints/{endpoint_id}/test", response_model=WebhookDeliveryPublic)
async def test_endpoint(
    endpoint_id: uuid.UUID, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> WebhookDeliveryPublic:
    endpoint = await uow.webhook_endpoints.get_for_org_or_404(endpoint_id, ctx.org_id)
    delivery = await WebhookService(uow).test_endpoint(endpoint)
    await uow.commit()
    return WebhookDeliveryPublic.model_validate(delivery)


@router.get("/deliveries", response_model=Page[WebhookDeliveryPublic])
async def list_deliveries(
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
) -> Page[WebhookDeliveryPublic]:
    result = await uow.webhook_deliveries.paginate_for_org(ctx.org_id, limit=limit, cursor=cursor)
    return Page(
        data=[WebhookDeliveryPublic.model_validate(d) for d in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )


@router.post("/deliveries/{delivery_id}/replay", response_model=Ack)
async def replay_delivery(
    delivery_id: uuid.UUID, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> Ack:
    from datetime import UTC, datetime

    from app.domain.enums import WebhookDeliveryStatus

    delivery = await uow.webhook_deliveries.get_for_org_or_404(delivery_id, ctx.org_id)
    delivery.status = WebhookDeliveryStatus.PENDING
    delivery.attempt = 0
    delivery.next_retry_at = datetime.now(UTC)
    await uow.commit()
    try:
        from app.workers.tasks.webhooks import deliver_webhook

        deliver_webhook.delay(str(delivery.id))
    except Exception:  # noqa: BLE001, S110
        pass
    return Ack(message="Delivery re-queued")
