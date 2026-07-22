"""Billing routes (Stripe). Management endpoints use dashboard JWT; the webhook is signature-verified."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request

from app.api.deps import UserPrincipal, get_uow, require_permission
from app.db.uow import UnitOfWork
from app.domain.permissions import Permission
from app.schemas.billing import (
    CheckoutRequest,
    CheckoutResponse,
    InvoicePublic,
    PlanPublic,
    PortalResponse,
    SubscriptionPublic,
)
from app.schemas.common import Message as Ack
from app.services.billing_service import BillingService

router = APIRouter(prefix="/billing", tags=["billing"])


@router.get("/plans", response_model=list[PlanPublic])
async def list_plans(
    principal: UserPrincipal = Depends(require_permission(Permission.BILLING_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> list[PlanPublic]:
    plans = await BillingService(uow).list_plans()
    return [PlanPublic.model_validate(p) for p in plans]


@router.get("/subscription", response_model=SubscriptionPublic)
async def get_subscription(
    principal: UserPrincipal = Depends(require_permission(Permission.BILLING_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> SubscriptionPublic:
    sub = await BillingService(uow).get_subscription(principal.org_id)  # type: ignore[arg-type]
    return SubscriptionPublic.model_validate(sub)


@router.post("/checkout", response_model=CheckoutResponse)
async def checkout(
    body: CheckoutRequest,
    principal: UserPrincipal = Depends(require_permission(Permission.BILLING_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> CheckoutResponse:
    url = await BillingService(uow).create_checkout(
        organization_id=principal.org_id,
        plan_code=body.plan_code,  # type: ignore[arg-type]
        success_url=body.success_url,
        cancel_url=body.cancel_url,
    )
    return CheckoutResponse(checkout_url=url)


@router.post("/portal", response_model=PortalResponse)
async def portal(
    principal: UserPrincipal = Depends(require_permission(Permission.BILLING_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> PortalResponse:
    url = await BillingService(uow).create_portal(organization_id=principal.org_id)  # type: ignore[arg-type]
    return PortalResponse(portal_url=url)


@router.get("/invoices", response_model=list[InvoicePublic])
async def list_invoices(
    principal: UserPrincipal = Depends(require_permission(Permission.BILLING_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> list[InvoicePublic]:
    invoices = await BillingService(uow).list_invoices(principal.org_id)  # type: ignore[arg-type]
    return [InvoicePublic.model_validate(i) for i in invoices]


@router.post("/webhook", response_model=Ack)
async def stripe_webhook(
    request: Request,
    stripe_signature: str = Header(default="", alias="Stripe-Signature"),
    uow: UnitOfWork = Depends(get_uow),
) -> Ack:
    payload = await request.body()
    service = BillingService(uow)
    event = service.verify_and_parse(payload, stripe_signature)
    await service.handle_event(event)
    return Ack(message="ok")
