"""Billing service — Stripe subscriptions, checkout, portal, and webhook reconciliation.

Stripe is imported lazily and only when configured, so the platform runs perfectly well in self-hosted mode
with billing disabled. When ``STRIPE_SECRET_KEY`` is unset, checkout/portal raise a clear 422.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.core.config import settings
from app.core.errors import NotFoundError, ValidationAppError
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import InvoiceStatus, SubscriptionStatus
from app.models.billing import Invoice, Plan, Subscription

logger = get_logger("billing")

_STATUS_MAP = {
    "trialing": SubscriptionStatus.TRIALING,
    "active": SubscriptionStatus.ACTIVE,
    "past_due": SubscriptionStatus.PAST_DUE,
    "canceled": SubscriptionStatus.CANCELED,
    "incomplete": SubscriptionStatus.INCOMPLETE,
    "unpaid": SubscriptionStatus.PAST_DUE,
}


class BillingService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    def _stripe(self):  # noqa: ANN202
        if not settings.stripe_secret_key:
            raise ValidationAppError("Billing is not configured", code="billing_disabled")
        import stripe

        stripe.api_key = settings.stripe_secret_key
        return stripe

    async def list_plans(self) -> list[Plan]:
        return await self.uow.plans.list_active()

    async def get_subscription(self, organization_id: uuid.UUID) -> Subscription:
        sub = await self.uow.subscriptions.get_for_org(organization_id)
        if sub is None:
            raise NotFoundError("No subscription found")
        return sub

    async def list_invoices(self, organization_id: uuid.UUID) -> list[Invoice]:
        return await self.uow.invoices.list_for_org(organization_id)

    async def create_checkout(
        self, *, organization_id: uuid.UUID, plan_code: str, success_url: str | None, cancel_url: str | None
    ) -> str:
        stripe = self._stripe()
        plan = await self.uow.plans.get_by_code(plan_code)
        if plan is None or not plan.stripe_price_id:
            raise ValidationAppError("Plan is not purchasable", code="plan_invalid")
        sub = await self.uow.subscriptions.get_for_org(organization_id)
        org = await self.uow.organizations.get(organization_id)

        customer_id = sub.stripe_customer_id if sub else None
        if not customer_id:
            customer = stripe.Customer.create(
                email=org.billing_email if org else None, metadata={"organization_id": str(organization_id)}
            )
            customer_id = customer["id"]
            if sub:
                sub.stripe_customer_id = customer_id
                await self.uow.commit()

        session = stripe.checkout.Session.create(
            mode="subscription",
            customer=customer_id,
            line_items=[{"price": plan.stripe_price_id, "quantity": 1}],
            success_url=success_url or f"{settings.dashboard_url}/billing?success=1",
            cancel_url=cancel_url or f"{settings.dashboard_url}/billing?canceled=1",
            metadata={"organization_id": str(organization_id), "plan_code": plan_code},
        )
        return session["url"]

    async def create_portal(self, *, organization_id: uuid.UUID) -> str:
        stripe = self._stripe()
        sub = await self.uow.subscriptions.get_for_org(organization_id)
        if sub is None or not sub.stripe_customer_id:
            raise ValidationAppError("No Stripe customer for this organization", code="no_customer")
        session = stripe.billing_portal.Session.create(
            customer=sub.stripe_customer_id, return_url=f"{settings.dashboard_url}/billing"
        )
        return session["url"]

    # ------------------------------------------------------------------ webhook
    def verify_and_parse(self, payload: bytes, signature: str) -> dict:
        stripe = self._stripe()
        if not settings.stripe_webhook_secret:
            raise ValidationAppError("Stripe webhook secret not configured", code="webhook_unconfigured")
        try:
            return stripe.Webhook.construct_event(payload, signature, settings.stripe_webhook_secret)
        except Exception as exc:  # noqa: BLE001
            raise ValidationAppError("Invalid Stripe signature", code="signature_invalid") from exc

    async def handle_event(self, event: dict) -> None:
        etype = event.get("type", "")
        obj = event.get("data", {}).get("object", {})
        if etype in ("customer.subscription.updated", "customer.subscription.created", "customer.subscription.deleted"):
            await self._sync_subscription(obj)
        elif etype in ("invoice.paid", "invoice.payment_succeeded", "invoice.payment_failed"):
            await self._sync_invoice(obj, failed=etype == "invoice.payment_failed")
        await self.uow.commit()

    async def _sync_subscription(self, obj: dict) -> None:
        sub = await self.uow.subscriptions.get_by_stripe_id(obj.get("id", ""))
        if sub is None:
            org_id = (obj.get("metadata") or {}).get("organization_id")
            if not org_id:
                return
            sub = await self.uow.subscriptions.get_for_org(uuid.UUID(org_id))
            if sub is None:
                return
            sub.stripe_subscription_id = obj.get("id")
        sub.status = _STATUS_MAP.get(obj.get("status", ""), sub.status)
        sub.cancel_at_period_end = bool(obj.get("cancel_at_period_end"))
        if obj.get("current_period_start"):
            sub.current_period_start = datetime.fromtimestamp(obj["current_period_start"], tz=UTC)
        if obj.get("current_period_end"):
            sub.current_period_end = datetime.fromtimestamp(obj["current_period_end"], tz=UTC)
        # Move the org onto the purchased plan.
        price_id = _first_price_id(obj)
        if price_id:
            for plan in await self.uow.plans.list_active():
                if plan.stripe_price_id == price_id:
                    sub.plan_id = plan.id
                    break

    async def _sync_invoice(self, obj: dict, *, failed: bool) -> None:
        existing = await self.uow.invoices.get_by_stripe_id(obj.get("id", ""))
        org_id = (obj.get("metadata") or {}).get("organization_id")
        organization_id = uuid.UUID(org_id) if org_id else (existing.organization_id if existing else None)
        if organization_id is None:
            # Resolve via customer → subscription.
            sub = None
            if obj.get("subscription"):
                sub = await self.uow.subscriptions.get_by_stripe_id(obj["subscription"])
            if sub is None:
                return
            organization_id = sub.organization_id

        invoice = existing or Invoice(organization_id=organization_id, stripe_invoice_id=obj.get("id"))
        invoice.amount_due_cents = obj.get("amount_due", 0)
        invoice.amount_paid_cents = obj.get("amount_paid", 0)
        invoice.currency = obj.get("currency", "usd")
        invoice.status = InvoiceStatus.UNCOLLECTIBLE if failed else InvoiceStatus(obj.get("status", "open"))
        invoice.hosted_invoice_url = obj.get("hosted_invoice_url")
        invoice.pdf_url = obj.get("invoice_pdf")
        if existing is None:
            self.uow.invoices.add(invoice)
        if failed:
            self.uow.notifications.enqueue(
                template="payment_failed", organization_id=organization_id, context={}
            )


def _first_price_id(subscription_obj: dict) -> str | None:
    try:
        return subscription_obj["items"]["data"][0]["price"]["id"]
    except (KeyError, IndexError, TypeError):
        return None
