"""Device and Session repositories."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.domain.enums import DeviceStatus
from app.models.device import Device, Session
from app.repositories.base import OrgScopedRepository, SQLAlchemyRepository


class DeviceRepository(OrgScopedRepository[Device]):
    model = Device

    async def get_for_org(self, id_: uuid.UUID | str, organization_id: uuid.UUID) -> Device | None:
        stmt = (
            select(Device)
            .where(Device.id == id_, Device.organization_id == organization_id, Device.deleted_at.is_(None))
            .options(selectinload(Device.session))
        )
        return await self._one(stmt)

    async def list_for_org(
        self, organization_id: uuid.UUID, *, status: DeviceStatus | None = None
    ) -> list[Device]:
        stmt = select(Device).where(
            Device.organization_id == organization_id, Device.deleted_at.is_(None)
        )
        if status is not None:
            stmt = stmt.where(Device.status == status)
        return list(await self._all(stmt.order_by(Device.created_at.desc())))

    async def count_active(self, organization_id: uuid.UUID) -> int:
        stmt = select(Device).where(
            Device.organization_id == organization_id, Device.deleted_at.is_(None)
        )
        return await self._count(stmt)

    async def list_stale(self, *, liveness_seconds: int | None = None) -> list[Device]:
        """Connected devices whose last heartbeat is older than the liveness window."""
        window = liveness_seconds or settings.bridge_liveness_seconds
        cutoff = datetime.now(UTC) - timedelta(seconds=window)
        stmt = select(Device).where(
            Device.status == DeviceStatus.CONNECTED,
            Device.deleted_at.is_(None),
            (Device.last_seen_at.is_(None)) | (Device.last_seen_at < cutoff),
        )
        return list(await self._all(stmt))


class SessionRepository(SQLAlchemyRepository[Session]):
    model = Session

    async def get_by_device(self, device_id: uuid.UUID) -> Session | None:
        return await self._one(select(Session).where(Session.device_id == device_id))
