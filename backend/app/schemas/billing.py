"""Billing schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.schemas.common import ORMModel


class PlanPublic(ORMModel):
    id: uuid.UUID
    code: str
    name: str
    price_cents_month: int
    included_messages: int
    max_devices: int
    max_team: int
    rate_limit_per_min: int
    webhook_endpoints: int
    storage_bytes: int
    features: dict = {}


class SubscriptionPublic(ORMModel):
    id: uuid.UUID
    status: str
    plan: PlanPublic
    trial_end: datetime | None = None
    current_period_start: datetime | None = None
    current_period_end: datetime | None = None
    cancel_at_period_end: bool


class InvoicePublic(ORMModel):
    id: uuid.UUID
    stripe_invoice_id: str | None = None
    amount_due_cents: int
    amount_paid_cents: int
    currency: str
    status: str
    hosted_invoice_url: str | None = None
    pdf_url: str | None = None
    period_start: datetime | None = None
    period_end: datetime | None = None
    created_at: datetime


class CheckoutRequest(BaseModel):
    plan_code: str
    success_url: str | None = None
    cancel_url: str | None = None


class CheckoutResponse(BaseModel):
    checkout_url: str


class PortalResponse(BaseModel):
    portal_url: str
