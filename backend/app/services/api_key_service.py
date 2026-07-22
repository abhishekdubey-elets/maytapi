"""API key management service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.core.security import generate_api_key
from app.db.uow import UnitOfWork
from app.models.api_key import ApiKey
from app.schemas.api_key import ApiKeyCreate, ApiKeyUpdate


class ApiKeyService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    async def create(
        self, *, organization_id: uuid.UUID, actor_user_id: uuid.UUID | None, data: ApiKeyCreate
    ) -> tuple[ApiKey, str]:
        generated = generate_api_key()
        key = ApiKey(
            organization_id=organization_id,
            created_by=actor_user_id,
            name=data.name,
            prefix=generated.prefix,
            key_hash=generated.key_hash,
            scopes=data.scopes,
            ip_allowlist=data.ip_allowlist,
            expires_at=data.expires_at,
            rate_limit_per_min=data.rate_limit_per_min,
        )
        self.uow.api_keys.add(key)
        self.uow.audit.record(
            action="apikey.create",
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            target_type="api_key",
            metadata={"name": data.name, "scopes": data.scopes},
        )
        await self.uow.flush()
        return key, generated.secret

    async def list(self, organization_id: uuid.UUID) -> list[ApiKey]:
        return await self.uow.api_keys.list_for_org(organization_id)

    async def get(self, organization_id: uuid.UUID, key_id: uuid.UUID) -> ApiKey:
        return await self.uow.api_keys.get_for_org_or_404(key_id, organization_id)

    async def rotate(self, key: ApiKey) -> tuple[ApiKey, str]:
        generated = generate_api_key()
        key.prefix = generated.prefix
        key.key_hash = generated.key_hash
        self.uow.audit.record(
            action="apikey.rotate",
            organization_id=key.organization_id,
            target_type="api_key",
            target_id=str(key.id),
        )
        return key, generated.secret

    async def update(self, key: ApiKey, data: ApiKeyUpdate) -> ApiKey:
        if data.name is not None:
            key.name = data.name
        if data.scopes is not None:
            key.scopes = data.scopes
        if data.ip_allowlist is not None:
            key.ip_allowlist = data.ip_allowlist
        if data.expires_at is not None:
            key.expires_at = data.expires_at
        if data.rate_limit_per_min is not None:
            key.rate_limit_per_min = data.rate_limit_per_min
        return key

    async def revoke(self, key: ApiKey) -> None:
        key.revoked_at = datetime.now(UTC)
        self.uow.audit.record(
            action="apikey.revoke",
            organization_id=key.organization_id,
            target_type="api_key",
            target_id=str(key.id),
        )
