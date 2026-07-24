"""Seed reference data + demo organizations/accounts.

Run with::

    python -m app.scripts.seed

Idempotent: re-running will not create duplicates.

Creates two accounts:
  * ``admin@openmaytapi.com``  — Free plan (1 device), for exercising plan limits.
  * ``demo@openmaytapi.com``   — Enterprise plan (100 devices, every feature unlocked), a dummy
    full-access account for testing multi-device and the rest of the platform without hitting quotas.
"""

from __future__ import annotations

import asyncio

from app.core.logging import configure_logging, get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import PlanCode, SubscriptionStatus, UserStatus
from app.services.auth_service import AuthService
from app.services.bootstrap import bootstrap_all

logger = get_logger("seed")

# Use a real, non-reserved TLD — EmailStr (email-validator) rejects `.local`/`.localhost`/etc.,
# which would otherwise let seeding create an account that can never log in through the API.
DEMO_EMAIL = "admin@openmaytapi.com"
DEMO_PASSWORD = "ChangeMe!123"

# Dummy full-access account: top plan + superadmin, so nothing is gated during testing.
FULL_EMAIL = "demo@openmaytapi.com"
FULL_PASSWORD = "ChangeMe!123"


async def _create_account(
    *, email: str, password: str, full_name: str, org_name: str, plan_code: str | None
) -> None:
    """Create a verified superadmin account; optionally pin its org to a specific plan."""
    async with UnitOfWork() as uow:
        if await uow.users.email_exists(email):
            logger.info("account_exists", email=email)
            return

        await AuthService(uow).register(
            email=email, password=password, full_name=full_name, organization_name=org_name
        )
        user = await uow.users.get_by_email(email)
        assert user is not None
        user.is_email_verified = True
        user.is_superadmin = True
        user.status = UserStatus.ACTIVE

        plan_note = "free"
        if plan_code:
            memberships = await uow.memberships.list_for_user(user.id)
            subscription = await uow.subscriptions.get_for_org(memberships[0].organization_id)
            plan = await uow.plans.get_by_code(plan_code)
            if subscription is not None and plan is not None:
                subscription.plan_id = plan.id
                subscription.status = SubscriptionStatus.ACTIVE
                subscription.trial_end = None
                plan_note = f"{plan.code} (devices={plan.max_devices}, team={plan.max_team})"

        await uow.commit()
        logger.info("account_created", email=email, password=password, plan=plan_note)


async def _seed() -> None:
    async with UnitOfWork() as uow:
        await bootstrap_all(uow)
        await uow.commit()
        logger.info("bootstrapped_permissions_roles_plans")

    await _create_account(
        email=DEMO_EMAIL,
        password=DEMO_PASSWORD,
        full_name="Demo Admin",
        org_name="Demo Org",
        plan_code=None,  # stays on Free — useful for testing quota enforcement
    )
    await _create_account(
        email=FULL_EMAIL,
        password=FULL_PASSWORD,
        full_name="Demo Full Access",
        org_name="Demo Enterprise Org",
        plan_code=PlanCode.ENTERPRISE,  # every limit unlocked
    )


def main() -> None:
    configure_logging()
    asyncio.run(_seed())


if __name__ == "__main__":
    main()
