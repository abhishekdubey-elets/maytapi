"""Idempotent bootstrap of platform-wide reference data.

Ensures the permission catalog, the five system roles (with their permission grants), and the default plan
catalog exist. Called by the seed script and by test fixtures so a fresh database is immediately usable.
"""

from __future__ import annotations

from app.db.uow import UnitOfWork
from app.domain.enums import PlanCode, SystemRole
from app.domain.permissions import ALL_PERMISSIONS, permissions_for_role
from app.models.billing import Plan
from app.models.organization import Permission, Role

# Default plan catalog. price is monthly USD cents.
DEFAULT_PLANS: list[dict] = [
    {
        "code": PlanCode.FREE,
        "name": "Free",
        "price_cents_month": 0,
        "included_messages": 1_000,
        "max_devices": 1,
        "max_team": 2,
        "rate_limit_per_min": 30,
        "webhook_endpoints": 1,
        "storage_bytes": 1_073_741_824,
        "features": {"support": "community"},
    },
    {
        "code": PlanCode.DEVELOPER,
        "name": "Developer",
        "price_cents_month": 2_900,
        "included_messages": 20_000,
        "max_devices": 3,
        "max_team": 5,
        "rate_limit_per_min": 120,
        "webhook_endpoints": 5,
        "storage_bytes": 10_737_418_240,
        "features": {"support": "email"},
    },
    {
        "code": PlanCode.BUSINESS,
        "name": "Business",
        "price_cents_month": 9_900,
        "included_messages": 200_000,
        "max_devices": 10,
        "max_team": 25,
        "rate_limit_per_min": 600,
        "webhook_endpoints": 25,
        "storage_bytes": 107_374_182_400,
        "features": {"support": "priority"},
    },
    {
        "code": PlanCode.ENTERPRISE,
        "name": "Enterprise",
        "price_cents_month": 49_900,
        "included_messages": 2_000_000,
        "max_devices": 100,
        "max_team": 500,
        "rate_limit_per_min": 3_000,
        "webhook_endpoints": 100,
        "storage_bytes": 1_099_511_627_776,
        "features": {"support": "sla", "sso": True},
    },
]


async def ensure_permissions(uow: UnitOfWork) -> dict[str, Permission]:
    existing = await uow.permissions.all_by_code()
    for code, description in ALL_PERMISSIONS.items():
        if code not in existing:
            perm = Permission(code=code, description=description)
            uow.permissions.add(perm)
            existing[code] = perm
    await uow.flush()
    return existing


async def ensure_system_roles(uow: UnitOfWork) -> dict[str, Role]:
    perms = await ensure_permissions(uow)
    roles: dict[str, Role] = {}
    for role_name in SystemRole:
        role = await uow.roles.get_system_role(role_name.value)
        if role is None:
            role = Role(name=role_name.value, is_system=True, organization_id=None)
            role.permissions = [perms[c] for c in permissions_for_role(role_name) if c in perms]
            uow.roles.add(role)
        else:
            # Additive top-up: permissions introduced after the role was first seeded (e.g. agent:*) are
            # granted on the next bootstrap. Never revokes, so manual grants on system roles survive.
            have = {p.code for p in role.permissions}
            role.permissions.extend(perms[c] for c in permissions_for_role(role_name) if c in perms and c not in have)
        roles[role_name.value] = role
    await uow.flush()
    return roles


async def ensure_plans(uow: UnitOfWork) -> dict[str, Plan]:
    plans: dict[str, Plan] = {}
    for spec in DEFAULT_PLANS:
        existing = await uow.plans.get_by_code(spec["code"])
        if existing is None:
            existing = Plan(**spec)
            uow.plans.add(existing)
        plans[spec["code"]] = existing
    await uow.flush()
    return plans


async def bootstrap_all(uow: UnitOfWork) -> None:
    await ensure_system_roles(uow)
    await ensure_plans(uow)
