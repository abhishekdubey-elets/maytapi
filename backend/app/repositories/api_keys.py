"""API key repository."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.api_key import ApiKey
from app.repositories.base import OrgScopedRepository


class ApiKeyRepository(OrgScopedRepository[ApiKey]):
    model = ApiKey

    async def list_by_prefix(self, prefix: str) -> list[ApiKey]:
        """All non-revoked keys sharing a lookup prefix (usually one). Verification is done in the service."""
        stmt = select(ApiKey).where(ApiKey.prefix == prefix, ApiKey.revoked_at.is_(None))
        return list(await self._all(stmt))

    async def list_for_org(self, org_id: uuid.UUID) -> list[ApiKey]:
        stmt = select(ApiKey).where(ApiKey.organization_id == org_id).order_by(ApiKey.created_at.desc())
        return list(await self._all(stmt))
