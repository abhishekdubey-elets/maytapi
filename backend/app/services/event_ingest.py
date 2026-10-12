"""Ingest bridge events into the control plane.

A single entry point (:func:`handle_bridge_event`) resolves the device, mutates domain state, appends to the
event journal, fans out webhooks, and pushes a realtime frame to the dashboard WebSocket hub via Redis
pub/sub. All within one transaction.
"""

from __future__ import annotations

import orjson

from app.channels.bridge_device import capture_inbound as capture_employee_inbound
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import DeviceStatus, EventType
from app.infra.bridge.schemas import BridgeEvent
from app.infra.redis import publish
from app.services.agent import jobs as agent_jobs
from app.services.agent.inbound import agent_should_handle
from app.services.device_service import DeviceService
from app.services.message_service import MessageService
from app.services.webhook_service import WebhookService

logger = get_logger("ingest")

WS_ORG_CHANNEL = "om:ws:org:{org_id}"


async def handle_bridge_event(uow: UnitOfWork, event: BridgeEvent) -> None:
    import uuid

    device = await uow.devices.get(uuid.UUID(event.device_id))
    if device is None:
        logger.warning("event_unknown_device", device_id=event.device_id, type=event.type)
        return

    org_id = device.organization_id
    devices = DeviceService(uow)
    agent_message_id: uuid.UUID | None = None
    employee_event_id: uuid.UUID | None = None
    messages = MessageService(uow)
    webhooks = WebhookService(uow)

    if event.type == "qr.updated":
        device.status = DeviceStatus.QR
        await _realtime(org_id, {"type": "qr.updated", "device_id": event.device_id, "data": event.data})
        await webhooks.record_event(
            organization_id=org_id, event_type=EventType.QR_UPDATED, device_id=device.id, data=event.data
        )

    elif event.type == "connection.update":
        await devices.apply_connection_update(
            device,
            status=event.data.get("status", ""),
            phone=event.data.get("phone"),
            wa_jid=event.data.get("wa_jid"),
            meta=event.data.get("meta"),
        )
        await _realtime(
            org_id,
            {"type": "connection.update", "device_id": event.device_id, "data": {"status": device.status}},
        )
        await webhooks.record_event(
            organization_id=org_id, event_type=EventType.CONNECTION_UPDATE, device_id=device.id, data=event.data
        )

    elif event.type == "message.received":
        message = await messages.ingest_inbound(device, event.data)
        payload = {
            "id": str(message.id),
            "from": message.from_jid,
            "type": message.type,
            "chat_jid": message.chat_jid,
            **message.payload,
        }
        await _realtime(org_id, {"type": "message.received", "device_id": event.device_id, "data": payload})
        await webhooks.record_event(
            organization_id=org_id, event_type=EventType.MESSAGE_RECEIVED, device_id=device.id, data=payload
        )
        if event.data.get("media"):
            await webhooks.record_event(
                organization_id=org_id, event_type=EventType.MEDIA_RECEIVED, device_id=device.id, data=payload
            )
        employee_event = await capture_employee_inbound(uow, device, message)
        if employee_event is not None:
            employee_event_id = employee_event.id
        elif await agent_should_handle(uow, device, message):
            agent_message_id = message.id

    elif event.type == "message.sent_from_phone":
        await messages.ingest_phone_outbound(device, event.data)

    elif event.type == "contacts.sync":
        if (device.meta or {}).get("sync_phone_messages"):
            rows = [c for c in (event.data.get("contacts") or []) if isinstance(c, dict)][:2000]
            await uow.device_contacts.upsert_many(org_id, device.id, rows)

    elif event.type == "history.sync":
        added = await messages.ingest_history(device, list(event.data.get("messages") or []))
        if added:
            logger.info("history_imported", device_id=str(device.id), added=added)

    elif event.type == "message.status":
        message = await messages.apply_status(device, event.data)
        status = event.data.get("status", "sent")
        event_type = {
            "delivered": EventType.MESSAGE_DELIVERED,
            "read": EventType.MESSAGE_READ,
            "sent": EventType.MESSAGE_SENT,
            "failed": EventType.MESSAGE_SENT,
        }.get(status, EventType.MESSAGE_SENT)
        data = {**event.data, "message_id": str(message.id) if message else None}
        await webhooks.record_event(organization_id=org_id, event_type=event_type, device_id=device.id, data=data)

    elif event.type in ("presence.update", "group.update"):
        et = EventType.PRESENCE_UPDATE if event.type == "presence.update" else EventType.GROUP_UPDATE
        await webhooks.record_event(organization_id=org_id, event_type=et, device_id=device.id, data=event.data)

    elif event.type == "session.expired":
        device.status = DeviceStatus.EXPIRED
        await webhooks.record_event(
            organization_id=org_id, event_type=EventType.SESSION_EXPIRED, device_id=device.id, data=event.data
        )

    await uow.commit()

    # After commit, so the worker can see the message. The agent never runs inside the bridge's request.
    if agent_message_id is not None:
        agent_jobs.enqueue("handle_inbound", message_id=str(agent_message_id))
    if employee_event_id is not None:
        agent_jobs.enqueue("employee.handle_inbound", event_id=str(employee_event_id))


async def _realtime(org_id: object, payload: dict) -> None:
    try:
        await publish(WS_ORG_CHANNEL.format(org_id=org_id), orjson.dumps(payload).decode())
    except Exception as exc:
        logger.debug("realtime_publish_failed", error=str(exc))
