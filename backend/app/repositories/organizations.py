"""Organization, membership, role, permission, and invitation repositories."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.security import hash_token
from app.models.organization import (
    Invitation,
    Membership,
    Organization,
    Permission,
    Role,
)
from app.repositories.base import SQLAlchemyRepository


class OrganizationRepository(SQLAlchemyRepository[Organization]):
    model = Organization

    async def get_by_slug(self, slug: str) -> Organization | None:
        stmt = select(Organization).where(Organization.slug == slug, Organization.deleted_at.is_(None))
        return await self._one(stmt)

    async def slug_exists(self, slug: str) -> bool:
        return await self.get_by_slug(slug) is not None


class MembershipRepository(SQLAlchemyRepository[Membership]):
    model = Membership

    async def get(self, id_: uuid.UUID | str) -> Membership | None:
        stmt = (
            select(Membership)
            .where(Membership.id == id_)
            .options(selectinload(Membership.role).selectinload(Role.permissions))
        )
        return await self._one(stmt)

    async def get_for_user_org(self, user_id: uuid.UUID, org_id: uuid.UUID) -> Membership | None:
        stmt = (
            select(Membership)
            .where(Membership.user_id == user_id, Membership.organization_id == org_id)
            .options(selectinload(Membership.role).selectinload(Role.permissions))
        )
        return await self._one(stmt)

    async def list_for_org(self, org_id: uuid.UUID) -> list[Membership]:
        stmt = (
            select(Membership)
            .where(Membership.organization_id == org_id)
            .options(selectinload(Membership.role), selectinload(Membership.user))
        )
        return list(await self._all(stmt))

    async def list_for_user(self, user_id: uuid.UUID) -> list[Membership]:
        stmt = (
            select(Membership)
            .where(Membership.user_id == user_id)
            .options(selectinload(Membership.organization), selectinload(Membership.role))
        )
        return list(await self._all(stmt))


class RoleRepository(SQLAlchemyRepository[Role]):
    model = Role

    async def get_system_role(self, name: str) -> Role | None:
        stmt = (
            select(Role)
            .where(Role.name == name, Role.is_system.is_(True), Role.organization_id.is_(None))
            .options(selectinload(Role.permissions))
        )
        return await self._one(stmt)

    async def list_for_org(self, org_id: uuid.UUID) -> list[Role]:
        stmt = (
            select(Role)
            .where((Role.organization_id == org_id) | (Role.is_system.is_(True)))
            .options(selectinload(Role.permissions))
        )
        return list(await self._all(stmt))


class PermissionRepository(SQLAlchemyRepository[Permission]):
    model = Permission

    async def get_by_code(self, code: str) -> Permission | None:
        return await self._one(select(Permission).where(Permission.code == code))

    async def all_by_code(self) -> dict[str, Permission]:
        rows = await self._all(select(Permission))
        return {p.code: p for p in rows}


class InvitationRepository(SQLAlchemyRepository[Invitation]):
    model = Invitation

    async def get_by_token(self, raw_token: str) -> Invitation | None:
        stmt = select(Invitation).where(Invitation.token_hash == hash_token(raw_token))
        return await self._one(stmt)

    async def list_for_org(self, org_id: uuid.UUID) -> list[Invitation]:
        stmt = select(Invitation).where(Invitation.organization_id == org_id)
        return list(await self._all(stmt))
