"""Audit log repository."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.audit import AuditLog
from app.repositories.base import SQLAlchemyRepository
from app.repositories.pagination import PageResult, keyset_paginate


class AuditRepository(SQLAlchemyRepository[AuditLog]):
    model = AuditLog

    def record(
        self,
        *,
        action: str,
        organization_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
        metadata: dict | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            action=action,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            target_type=target_type,
            target_id=target_id,
            ip=ip,
            user_agent=user_agent,
            metadata_=metadata or {},
        )
        return self.add(entry)

    async def list_for_org(self, org_id: uuid.UUID, *, limit: int = 100) -> list[AuditLog]:
        stmt = (
            select(AuditLog).where(AuditLog.organization_id == org_id).order_by(AuditLog.created_at.desc()).limit(limit)
        )
        return list(await self._all(stmt))

    async def paginate(
        self,
        org_id: uuid.UUID,
        *,
        limit: int = 50,
        cursor: str | None = None,
        action: str | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> PageResult[AuditLog]:
        """Cursor-paginated audit trail for an organization, newest first."""
        stmt = select(AuditLog).where(AuditLog.organization_id == org_id)
        if action:
            stmt = stmt.where(AuditLog.action.ilike(f"%{action}%"))
        if actor_user_id is not None:
            stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
        return await keyset_paginate(self.session, stmt, AuditLog, limit=limit, cursor=cursor)
