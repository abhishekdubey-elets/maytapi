"""Device and Session repositories."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.domain.enums import DeviceStatus
from app.models.device import Device, DeviceContact, Session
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

    async def list_for_org(self, organization_id: uuid.UUID, *, status: DeviceStatus | None = None) -> list[Device]:
        stmt = select(Device).where(Device.organization_id == organization_id, Device.deleted_at.is_(None))
        if status is not None:
            stmt = stmt.where(Device.status == status)
        return list(await self._all(stmt.order_by(Device.created_at.desc())))

    async def count_active(self, organization_id: uuid.UUID) -> int:
        stmt = select(Device).where(Device.organization_id == organization_id, Device.deleted_at.is_(None))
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


class DeviceContactRepository(OrgScopedRepository[DeviceContact]):
    model = DeviceContact

    async def upsert_many(self, organization_id: uuid.UUID, device_id: uuid.UUID, rows: list[dict]) -> int:
        """Insert/refresh contacts; a missing name never erases a known one."""
        values = [
            {
                "organization_id": organization_id,
                "device_id": device_id,
                "jid": r["jid"][:64],
                "lid": (r.get("lid") or None) and r["lid"][:64],
                "phone": (r.get("phone") or None) and r["phone"][:20],
                "saved_name": (r.get("saved_name") or None) and r["saved_name"][:200],
                "push_name": (r.get("push_name") or None) and r["push_name"][:200],
            }
            for r in rows
            if r.get("jid")
        ]
        if not values:
            return 0
        stmt = insert(DeviceContact).values(values)
        ex = stmt.excluded
        stmt = stmt.on_conflict_do_update(
            constraint="uq_device_contact_jid",
            set_={
                "lid": func.coalesce(ex.lid, DeviceContact.lid),
                "phone": func.coalesce(ex.phone, DeviceContact.phone),
                "saved_name": func.coalesce(ex.saved_name, DeviceContact.saved_name),
                "push_name": func.coalesce(ex.push_name, DeviceContact.push_name),
                "updated_at": func.now(),
            },
        )
        await self.session.execute(stmt)
        return len(values)

    async def search(
        self, organization_id: uuid.UUID, needle: str, *, device_id: uuid.UUID | None = None, limit: int = 20
    ) -> list[DeviceContact]:
        digits = "".join(ch for ch in needle if ch.isdigit())
        stmt = select(DeviceContact).where(DeviceContact.organization_id == organization_id)
        if device_id is not None:
            stmt = stmt.where(DeviceContact.device_id == device_id)
        if len(digits) >= 6:
            stmt = stmt.where(DeviceContact.phone.like(f"%{digits[-10:]}"))
        else:
            pattern = f"%{needle.strip()}%"
            stmt = stmt.where(or_(DeviceContact.saved_name.ilike(pattern), DeviceContact.push_name.ilike(pattern)))
        return list(await self._all(stmt.limit(limit)))

    async def names_for(self, organization_id: uuid.UUID, jids: list[str]) -> dict[str, str]:
        """jid (phone or LID form) -> best display name (saved name first)."""
        jids = [j for j in set(jids) if j]
        if not jids:
            return {}
        stmt = select(DeviceContact).where(
            DeviceContact.organization_id == organization_id,
            or_(DeviceContact.jid.in_(jids), DeviceContact.lid.in_(jids)),
        )
        out: dict[str, str] = {}
        for c in await self._all(stmt):
            name = c.saved_name or c.push_name
            if name:
                out.setdefault(c.jid, name)
                if c.lid:
                    out.setdefault(c.lid, name)
        return out
