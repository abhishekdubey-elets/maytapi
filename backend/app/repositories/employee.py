"""Repositories for the AI employee bounded context."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select

from app.domain.enums import AgentConversationStatus, EmployeeIdentityStatus
from app.models.employee import (
    EmployeeConversation,
    EmployeeIdentity,
    EmployeeInboundEvent,
    EmployeeLinkCode,
    EmployeeMessage,
    EmployeeSettings,
)
from app.repositories.base import OrgScopedRepository, SQLAlchemyRepository
from app.repositories.pagination import PageResult, keyset_paginate


class EmployeeSettingsRepository(OrgScopedRepository[EmployeeSettings]):
    model = EmployeeSettings

    async def get_by_org(self, org_id: uuid.UUID) -> EmployeeSettings | None:
        return await self._one(select(EmployeeSettings).where(EmployeeSettings.organization_id == org_id))


class EmployeeIdentityRepository(OrgScopedRepository[EmployeeIdentity]):
    model = EmployeeIdentity

    async def get_active(self, channel: str, external_id: str) -> EmployeeIdentity | None:
        return await self._one(
            select(EmployeeIdentity).where(
                EmployeeIdentity.channel == channel,
                EmployeeIdentity.external_id == external_id,
                EmployeeIdentity.status == EmployeeIdentityStatus.ACTIVE,
            )
        )

    async def get_any(self, channel: str, external_id: str) -> EmployeeIdentity | None:
        return await self._one(
            select(EmployeeIdentity).where(
                EmployeeIdentity.channel == channel, EmployeeIdentity.external_id == external_id
            )
        )

    async def list_for_user(self, org_id: uuid.UUID, user_id: uuid.UUID) -> list[EmployeeIdentity]:
        stmt = select(EmployeeIdentity).where(
            EmployeeIdentity.organization_id == org_id, EmployeeIdentity.user_id == user_id
        )
        return list(await self._all(stmt.order_by(EmployeeIdentity.created_at.desc())))

    async def list_for_org(self, org_id: uuid.UUID) -> list[EmployeeIdentity]:
        stmt = select(EmployeeIdentity).where(EmployeeIdentity.organization_id == org_id)
        return list(await self._all(stmt.order_by(EmployeeIdentity.created_at.desc())))


class EmployeeLinkCodeRepository(SQLAlchemyRepository[EmployeeLinkCode]):
    model = EmployeeLinkCode

    async def get_by_hash(self, code_hash: str) -> EmployeeLinkCode | None:
        return await self._one(select(EmployeeLinkCode).where(EmployeeLinkCode.code_hash == code_hash))

    async def pending(self, org_id: uuid.UUID, *, user_id: uuid.UUID | None = None) -> list[EmployeeLinkCode]:
        from datetime import UTC, datetime

        stmt = select(EmployeeLinkCode).where(
            EmployeeLinkCode.organization_id == org_id,
            EmployeeLinkCode.used_at.is_(None),
            EmployeeLinkCode.expires_at > datetime.now(UTC),
            EmployeeLinkCode.phone.isnot(None),
        )
        if user_id is not None:
            stmt = stmt.where(EmployeeLinkCode.user_id == user_id)
        return list(await self._all(stmt.order_by(EmployeeLinkCode.created_at.desc()).limit(100)))


class EmployeeInboundEventRepository(SQLAlchemyRepository[EmployeeInboundEvent]):
    model = EmployeeInboundEvent


class EmployeeConversationRepository(OrgScopedRepository[EmployeeConversation]):
    model = EmployeeConversation

    async def active_for_user(self, org_id: uuid.UUID, user_id: uuid.UUID, channel: str) -> EmployeeConversation | None:
        stmt = (
            select(EmployeeConversation)
            .where(
                EmployeeConversation.organization_id == org_id,
                EmployeeConversation.user_id == user_id,
                EmployeeConversation.channel == channel,
                EmployeeConversation.status == AgentConversationStatus.ACTIVE,
            )
            .order_by(EmployeeConversation.created_at.desc())
            .limit(1)
        )
        return await self._one(stmt)

    async def paginate(
        self, org_id: uuid.UUID, *, user_id: uuid.UUID | None = None, limit: int = 50, cursor: str | None = None
    ) -> PageResult[EmployeeConversation]:
        stmt = select(EmployeeConversation).where(self._org_filter(org_id))
        if user_id is not None:
            stmt = stmt.where(EmployeeConversation.user_id == user_id)
        return await keyset_paginate(self.session, stmt, EmployeeConversation, limit=limit, cursor=cursor)


class EmployeeMessageRepository(OrgScopedRepository[EmployeeMessage]):
    model = EmployeeMessage

    async def get_by_external(self, channel: str, external_message_id: str) -> EmployeeMessage | None:
        return await self._one(
            select(EmployeeMessage).where(
                EmployeeMessage.channel == channel, EmployeeMessage.external_message_id == external_message_id
            )
        )

    async def recent(
        self, conversation_id: uuid.UUID, *, after: datetime | None = None, limit: int = 20
    ) -> list[EmployeeMessage]:
        stmt = select(EmployeeMessage).where(EmployeeMessage.conversation_id == conversation_id)
        if after is not None:
            stmt = stmt.where(EmployeeMessage.created_at > after)
        rows = list(await self._all(stmt.order_by(EmployeeMessage.created_at.desc()).limit(limit)))
        rows.reverse()
        return rows

    async def list_for_conversation(self, conversation_id: uuid.UUID) -> list[EmployeeMessage]:
        stmt = select(EmployeeMessage).where(EmployeeMessage.conversation_id == conversation_id)
        return list(await self._all(stmt.order_by(EmployeeMessage.created_at)))

    async def pending_for_run(self, run_id: uuid.UUID) -> list[EmployeeMessage]:
        stmt = select(EmployeeMessage).where(
            EmployeeMessage.agent_run_id == run_id, EmployeeMessage.delivery_status == "pending"
        )
        return list(await self._all(stmt))
