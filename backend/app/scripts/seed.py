"""Seed reference data + a demo organization/admin.

Run with::

    python -m app.scripts.seed

Idempotent: re-running will not create duplicates.
"""

from __future__ import annotations

import asyncio

from app.core.logging import configure_logging, get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import UserStatus
from app.services.auth_service import AuthService
from app.services.bootstrap import bootstrap_all

logger = get_logger("seed")

# Use a real, non-reserved TLD — EmailStr (email-validator) rejects `.local`/`.localhost`/etc.,
# which would otherwise let seeding create an account that can never log in through the API.
DEMO_EMAIL = "admin@openmaytapi.com"
DEMO_PASSWORD = "ChangeMe!123"


async def _seed() -> None:
    async with UnitOfWork() as uow:
        await bootstrap_all(uow)
        await uow.commit()
        logger.info("bootstrapped_permissions_roles_plans")

    async with UnitOfWork() as uow:
        if await uow.users.email_exists(DEMO_EMAIL):
            logger.info("demo_admin_exists", email=DEMO_EMAIL)
            return
        service = AuthService(uow)
        await service.register(
            email=DEMO_EMAIL,
            password=DEMO_PASSWORD,
            full_name="Demo Admin",
            organization_name="Demo Org",
        )
        user = await uow.users.get_by_email(DEMO_EMAIL)
        assert user is not None
        user.is_email_verified = True
        user.is_superadmin = True
        user.status = UserStatus.ACTIVE
        await uow.commit()
        logger.info("demo_admin_created", email=DEMO_EMAIL, password=DEMO_PASSWORD)


def main() -> None:
    configure_logging()
    asyncio.run(_seed())


if __name__ == "__main__":
    main()
