"""QR-linked device channel for the AI employee (Baileys bridge) - no Meta developer account needed.

An org admin designates one of its QR-linked devices as the "AI employee device". Staff message that number;
inbound messages arrive through the existing bridge event ingest, and replies go out through the existing
``MessageService.send_text`` (so they appear in the message log and count toward quotas like any message).

Differences from the Cloud API channel: no interactive buttons (approvals use the typed ``APPROVE <code>``),
and this is unofficial WhatsApp Web automation - use a spare number, not a personal one.

Identity scoping: ``external_id = "<device_id>:<sender jid>"`` so a link made through one org's device can
never be used through another org's device.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.channels.base import Button, ChannelSendError, InboundMessage
from app.core.errors import AppError, BridgeUnavailableError
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import MessageDirection, MessageType
from app.models.device import Device
from app.models.employee import EmployeeInboundEvent
from app.models.message import Message

logger = get_logger("employee.bridge_device")

CHANNEL = "wa_device"
_SUPPORTED = {MessageType.TEXT}


def device_external_id(device_id: uuid.UUID, jid: str) -> str:
    return f"{device_id}:{jid}"


def split_external_id(external_id: str) -> tuple[uuid.UUID, str]:
    device_part, _, jid = external_id.partition(":")
    return uuid.UUID(device_part), jid


def _ignorable(chat_jid: str) -> bool:
    return chat_jid.endswith(("@g.us", "@broadcast", "@newsletter")) or chat_jid.startswith("status@")


async def is_employee_device(uow: UnitOfWork, device: Device) -> bool:
    org_settings = await uow.employee_settings.get_by_org(device.organization_id)
    return bool(org_settings and org_settings.bridge_device_id == device.id)


def _jid_phone(jid: str | None) -> str | None:
    local, _, server = (jid or "").partition("@")
    number = local.split(":")[0]
    return number if server in ("s.whatsapp.net", "c.us") and number.isdigit() else None


async def _sender_phone(uow: UnitOfWork, device: Device, chat_jid: str, payload: dict) -> str | None:
    """The sender's real number: from the JID, the phone-number alias WhatsApp sends with privacy IDs (@lid),
    or the device's contact list. None when it can't be verified."""
    phone = _jid_phone(chat_jid) or _jid_phone(payload.get("sender_pn"))
    if phone:
        return phone
    if chat_jid.endswith("@lid"):
        from sqlalchemy import select

        from app.models.device import DeviceContact

        row = await uow.session.scalar(
            select(DeviceContact.phone).where(DeviceContact.device_id == device.id, DeviceContact.lid == chat_jid)
        )
        return row or None
    return None


async def capture_inbound(uow: UnitOfWork, device: Device, message: Message) -> EmployeeInboundEvent | None:
    """Called from bridge event ingest (same transaction). Returns the event to enqueue after commit, or None."""
    if message.direction != MessageDirection.INBOUND or not message.chat_jid or _ignorable(message.chat_jid):
        return None
    if not await is_employee_device(uow, device):
        return None
    payload = message.payload or {}
    text = str(payload.get("text") or payload.get("caption") or "")
    inbound = InboundMessage(
        channel=CHANNEL,
        external_message_id=f"{device.id}:{message.wa_message_id or message.id}",
        sender_external_id=device_external_id(device.id, message.chat_jid),
        sender_name=payload.get("push_name"),
        sender_phone=await _sender_phone(uow, device, message.chat_jid, payload),
        text=text,
        timestamp=message.timestamp or datetime.now(UTC),
        is_supported=message.type in _SUPPORTED,
        unsupported_reason=None if message.type in _SUPPORTED else f"{message.type} messages",
        metadata={
            "device_id": str(device.id),
            "chat_jid": message.chat_jid,
            "wa_message_id": message.wa_message_id,
            "message_id": str(message.id),
        },
    )
    event = EmployeeInboundEvent(
        channel=CHANNEL,
        external_id=inbound.external_message_id,
        sender_external_id=inbound.sender_external_id,
        payload=inbound.model_dump(mode="json"),
    )
    uow.employee_events.add(event)
    await uow.flush()
    return event


class BridgeDeviceSender:
    """Outbound side of the device channel, built per message (it needs the org's UoW and the device)."""

    channel = CHANNEL
    supports_buttons = False

    def __init__(self, uow: UnitOfWork, device_id: uuid.UUID) -> None:
        self.uow = uow
        self.device_id = device_id

    async def _device(self) -> Device:
        device = await self.uow.devices.get(self.device_id)
        if device is None:
            raise ChannelSendError("AI employee device no longer exists", retryable=False)
        return device

    async def send_text(self, to: str, text: str, *, client_ref: str | None = None) -> list[str]:
        from app.schemas.message import SendMessageRequest
        from app.services.message_service import MessageService

        device = await self._device()
        try:
            accepted = await MessageService(self.uow).send_text(
                device.organization_id, SendMessageRequest(device_id=device.id, to=to, text=text), client_ref=client_ref
            )
        except BridgeUnavailableError as exc:
            raise ChannelSendError("bridge unavailable", retryable=True) from exc
        except AppError as exc:  # device disconnected, quota reached, ...
            raise ChannelSendError(exc.message, retryable=False) from exc
        return [accepted.wa_message_id or str(accepted.message_id)]

    async def send_buttons(
        self, to: str, text: str, buttons: list[Button], *, client_ref: str | None = None
    ) -> list[str]:
        # WhatsApp Web has no reply buttons; the approval prompt already contains "APPROVE <code>".
        return await self.send_text(to, text, client_ref=client_ref)

    async def mark_read(self, inbound: InboundMessage) -> None:
        from app.infra.bridge import get_bridge_client

        chat_jid = inbound.metadata.get("chat_jid")
        wa_id = inbound.metadata.get("wa_message_id")
        if not chat_jid:
            return
        try:
            bridge = get_bridge_client()
            if wa_id:
                await bridge.mark_read(self.device_id, chat_jid, [wa_id])
            await bridge.set_presence(self.device_id, chat_jid, "composing")
        except Exception as exc:  # receipts / typing are best effort
            logger.debug("employee_device_presence_failed", error=str(exc))
