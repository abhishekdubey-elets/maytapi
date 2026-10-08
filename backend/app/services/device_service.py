"""Device / WhatsApp session lifecycle service.

Coordinates the durable ``Device``/``Session`` rows with the stateful bridge: create → QR → connected,
reconnect, logout, delete, plus applying inbound bridge connection/QR events to the device row.
"""

from __future__ import annotations

import asyncio
import uuid

from app.core.errors import QuotaExceededError
from app.core.logging import get_logger
from app.core.utils import qr_svg as _qr_svg
from app.db.uow import UnitOfWork
from app.domain.enums import DeviceStatus, EventType, SessionState
from app.infra.bridge import BridgeClient, get_bridge_client
from app.models.device import Device, Session
from app.schemas.device import QrResponse

logger = get_logger("device")


class DeviceService:
    def __init__(self, uow: UnitOfWork, bridge: BridgeClient | None = None) -> None:
        self.uow = uow
        self.bridge = bridge or get_bridge_client()

    async def create(
        self, *, organization_id: uuid.UUID, name: str, actor_user_id: uuid.UUID | None, mirror_chats: bool = False
    ) -> Device:
        await self._enforce_device_quota(organization_id)

        device = Device(
            organization_id=organization_id,
            name=name,
            status=DeviceStatus.INITIALIZING,
            meta={"sync_phone_messages": True} if mirror_chats else {},
        )
        self.uow.devices.add(device)
        await self.uow.flush()
        self.uow.sessions.add(Session(device_id=device.id, state=SessionState.PENDING))
        self.uow.audit.record(
            action="device.create",
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            target_type="device",
            target_id=str(device.id),
            metadata={"name": name},
        )
        await self.uow.commit()

        # Ask the bridge to open a session. If it is momentarily unavailable the device persists and the
        # user can retry via /qr or /reconnect.
        try:
            await self.bridge.create_session(device.id, organization_id)
            device.status = DeviceStatus.QR
            await self.uow.commit()
        except Exception as exc:
            logger.warning("bridge_create_session_failed", device_id=str(device.id), error=str(exc))
        return device

    async def get_qr(self, device: Device) -> QrResponse:
        """Fetch the current QR (or connection state) for a device from the bridge.

        Self-healing: if the bridge has no active QR (session never started, or Baileys gave up on an
        unscanned code and the socket closed), (re)start the session and wait briefly for a fresh QR. This
        makes a simple ``GET /qr`` poll enough to always surface a scannable code.
        """
        if device.status == DeviceStatus.CONNECTED:
            return QrResponse(device_id=device.id, status=device.status, message="Device already connected")

        status = await self.bridge.get_session(device.id)

        # Self-heal ONLY a fully-dead session (bridge has no socket at all) and at most once per 20s. We must
        # never restart a session that is merely 'qr'/'connecting' — doing so orphans the QR the user is
        # about to scan (session churn) and the pairing silently fails.
        if not status.qr and (status.status or "disconnected") == "disconnected":
            may_restart = False
            try:
                from app.infra.redis import idempotency_set

                may_restart = await idempotency_set(f"qr-restart:{device.id}", "1", ttl_seconds=20)
            except Exception:
                may_restart = False
            if may_restart:
                try:
                    await self.bridge.create_session(device.id, device.organization_id)
                except Exception as exc:
                    logger.warning("bridge_qr_restart_failed", device_id=str(device.id), error=str(exc))
                for _ in range(10):  # up to ~4s for Baileys to emit the first QR
                    await asyncio.sleep(0.4)
                    status = await self.bridge.get_session(device.id)
                    if status.qr or status.status == "connected":
                        break

        qr_svg = _qr_svg(status.qr) if status.qr else None
        return QrResponse(
            device_id=device.id,
            status=status.status or device.status,
            qr=status.qr,
            qr_svg=qr_svg,
            expires_in=60 if status.qr else None,
            message=None if status.qr else "Starting session — the QR will appear shortly.",
        )

    async def reconnect(
        self, device: Device, *, actor_user_id: uuid.UUID | None = None, via: str | None = None
    ) -> None:
        await self.bridge.reconnect(device.id)
        device.status = DeviceStatus.INITIALIZING
        self.uow.audit.record(
            action="device.reconnect",
            organization_id=device.organization_id,
            actor_user_id=actor_user_id,
            target_type="device",
            target_id=str(device.id),
            metadata={"via": via} if via else None,
        )
        await self.uow.commit()

    async def logout(self, device: Device, *, actor_user_id: uuid.UUID | None = None, via: str | None = None) -> None:
        try:
            await self.bridge.logout(device.id)
        except Exception as exc:
            logger.warning("bridge_logout_failed", device_id=str(device.id), error=str(exc))
        device.status = DeviceStatus.DISCONNECTED
        if device.session:
            device.session.state = SessionState.REVOKED
        self.uow.audit.record(
            action="device.logout",
            organization_id=device.organization_id,
            actor_user_id=actor_user_id,
            target_type="device",
            target_id=str(device.id),
            metadata={"via": via} if via else None,
        )
        await self.uow.commit()

    async def delete(self, device: Device, *, actor_user_id: uuid.UUID | None = None, via: str | None = None) -> None:
        from datetime import UTC, datetime

        try:
            await self.bridge.delete_session(device.id)
        except Exception as exc:
            logger.warning("bridge_delete_failed", device_id=str(device.id), error=str(exc))
        device.deleted_at = datetime.now(UTC)
        device.status = DeviceStatus.DISCONNECTED
        self.uow.audit.record(
            action="device.delete",
            organization_id=device.organization_id,
            actor_user_id=actor_user_id,
            target_type="device",
            target_id=str(device.id),
            metadata={"via": via} if via else None,
        )
        await self.uow.commit()

    # ------------------------------------------------------------------ event application
    async def apply_connection_update(
        self, device: Device, *, status: str, phone: str | None, wa_jid: str | None, meta: dict | None
    ) -> None:
        """Apply a bridge ``connection.update`` event to the device row."""
        from datetime import UTC, datetime

        mapping = {
            "connected": DeviceStatus.CONNECTED,
            "disconnected": DeviceStatus.DISCONNECTED,
            "banned": DeviceStatus.BANNED,
            "qr": DeviceStatus.QR,
        }
        device.status = mapping.get(status, device.status)
        device.last_seen_at = datetime.now(UTC)
        if phone:
            device.phone_number = phone.lstrip("+")
        if wa_jid:
            device.wa_jid = wa_jid
        if meta:
            device.meta = {**device.meta, **meta}
        if device.session and device.status == DeviceStatus.CONNECTED:
            device.session.state = SessionState.ACTIVE
            device.session.last_heartbeat_at = datetime.now(UTC)

    async def heartbeat(self, device: Device) -> None:
        from datetime import UTC, datetime

        device.last_seen_at = datetime.now(UTC)
        if device.session:
            device.session.last_heartbeat_at = datetime.now(UTC)

    # ------------------------------------------------------------------ internals
    async def _enforce_device_quota(self, organization_id: uuid.UUID) -> None:
        sub = await self.uow.subscriptions.get_for_org(organization_id)
        if sub is None:
            return
        active = await self.uow.devices.count_active(organization_id)
        if active >= sub.plan.max_devices:
            raise QuotaExceededError(
                f"Device limit reached ({sub.plan.max_devices}). Upgrade your plan.",
                code="device_limit",
                details={"limit": sub.plan.max_devices, "current": active},
            )


# Convenience for callers/tests that want the connection event type constant.
CONNECTION_EVENT = EventType.CONNECTION_UPDATE
