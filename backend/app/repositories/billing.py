"""Plan, subscription, and invoice repositories."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.billing import Invoice, Plan, Subscription
from app.repositories.base import SQLAlchemyRepository


class PlanRepository(SQLAlchemyRepository[Plan]):
    model = Plan

    async def get_by_code(self, code: str) -> Plan | None:
        return await self._one(select(Plan).where(Plan.code == code))

    async def list_active(self) -> list[Plan]:
        stmt = select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price_cents_month)
        return list(await self._all(stmt))


class SubscriptionRepository(SQLAlchemyRepository[Subscription]):
    model = Subscription

    async def get_for_org(self, org_id: uuid.UUID) -> Subscription | None:
        stmt = select(Subscription).where(Subscription.organization_id == org_id)
        return await self._one(stmt)

    async def get_by_stripe_id(self, stripe_subscription_id: str) -> Subscription | None:
        stmt = select(Subscription).where(
            Subscription.stripe_subscription_id == stripe_subscription_id
        )
        return await self._one(stmt)


class InvoiceRepository(SQLAlchemyRepository[Invoice]):
    model = Invoice

    async def get_by_stripe_id(self, stripe_invoice_id: str) -> Invoice | None:
        stmt = select(Invoice).where(Invoice.stripe_invoice_id == stripe_invoice_id)
        return await self._one(stmt)

    async def list_for_org(self, org_id: uuid.UUID) -> list[Invoice]:
        stmt = select(Invoice).where(Invoice.organization_id == org_id).order_by(Invoice.created_at.desc())
        return list(await self._all(stmt))
