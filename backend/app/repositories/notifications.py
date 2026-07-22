"""Notification queue repository."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.domain.enums import NotificationStatus
from app.models.notification import Notification
from app.repositories.base import SQLAlchemyRepository


class NotificationRepository(SQLAlchemyRepository[Notification]):
    model = Notification

    def enqueue(
        self,
        *,
        template: str,
        channel: str = "email",
        organization_id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        context: dict | None = None,
    ) -> Notification:
        note = Notification(
            template=template,
            channel=channel,
            organization_id=organization_id,
            user_id=user_id,
            context=context or {},
            status=NotificationStatus.QUEUED,
        )
        return self.add(note)

    async def list_queued(self, *, limit: int = 100) -> list[Notification]:
        stmt = (
            select(Notification)
            .where(Notification.status == NotificationStatus.QUEUED)
            .order_by(Notification.created_at.asc())
            .limit(limit)
        )
        return list(await self._all(stmt))
