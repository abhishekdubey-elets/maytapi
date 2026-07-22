"""Webhook endpoint, event, and delivery repositories."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import or_, select

from app.domain.enums import WebhookDeliveryStatus
from app.models.webhook import Event, WebhookDelivery, WebhookEndpoint
from app.repositories.base import OrgScopedRepository
from app.repositories.pagination import PageResult, keyset_paginate


class WebhookEndpointRepository(OrgScopedRepository[WebhookEndpoint]):
    model = WebhookEndpoint

    async def list_for_org(self, organization_id: uuid.UUID) -> list[WebhookEndpoint]:
        stmt = select(WebhookEndpoint).where(WebhookEndpoint.organization_id == organization_id)
        return list(await self._all(stmt.order_by(WebhookEndpoint.created_at.desc())))

    async def active_for_event(
        self, organization_id: uuid.UUID, event_type: str
    ) -> list[WebhookEndpoint]:
        stmt = select(WebhookEndpoint).where(
            WebhookEndpoint.organization_id == organization_id,
            WebhookEndpoint.is_active.is_(True),
        )
        endpoints = await self._all(stmt)
        return [e for e in endpoints if e.subscribes_to(event_type)]

    async def count_for_org(self, organization_id: uuid.UUID) -> int:
        return await self._count(
            select(WebhookEndpoint).where(WebhookEndpoint.organization_id == organization_id)
        )


class EventRepository(OrgScopedRepository[Event]):
    model = Event

    async def list_for_org(self, organization_id: uuid.UUID, *, limit: int = 100) -> list[Event]:
        stmt = (
            select(Event)
            .where(Event.organization_id == organization_id)
            .order_by(Event.created_at.desc())
            .limit(limit)
        )
        return list(await self._all(stmt))


class WebhookDeliveryRepository(OrgScopedRepository[WebhookDelivery]):
    model = WebhookDelivery

    async def list_due(self, *, limit: int = 100) -> list[WebhookDelivery]:
        now = datetime.now(UTC)
        stmt = (
            select(WebhookDelivery)
            .where(
                WebhookDelivery.status.in_(
                    [WebhookDeliveryStatus.PENDING, WebhookDeliveryStatus.FAILED]
                ),
                or_(WebhookDelivery.next_retry_at.is_(None), WebhookDelivery.next_retry_at <= now),
            )
            .order_by(WebhookDelivery.next_retry_at.asc().nullsfirst())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list(await self._all(stmt))

    async def paginate_for_org(
        self, organization_id: uuid.UUID, *, limit: int = 50, cursor: str | None = None
    ) -> PageResult[WebhookDelivery]:
        stmt = select(WebhookDelivery).where(WebhookDelivery.organization_id == organization_id)
        return await keyset_paginate(self.session, stmt, WebhookDelivery, limit=limit, cursor=cursor)
