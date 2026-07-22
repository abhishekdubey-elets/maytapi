"""Device liveness reaper — marks connected devices with no recent heartbeat as disconnected."""

from __future__ import annotations

from app.core.logging import get_logger
from app.db.session import session_scope
from app.domain.enums import DeviceStatus, EventType
from app.workers.celery_app import celery, run_async

logger = get_logger("device_worker")


@celery.task(name="devices.reap_stale")
def reap_stale_devices() -> dict:
    return run_async(_reap())


async def _reap() -> dict:
    from app.db.uow import UnitOfWork
    from app.services.webhook_service import WebhookService

    reaped = 0
    async with session_scope() as session:
        uow = UnitOfWork(session)
        webhooks = WebhookService(uow)
        stale = await uow.devices.list_stale()
        for device in stale:
            device.status = DeviceStatus.DISCONNECTED
            await webhooks.record_event(
                organization_id=device.organization_id,
                event_type=EventType.CONNECTION_UPDATE,
                device_id=device.id,
                data={"status": "disconnected", "reason": "heartbeat_timeout"},
            )
            reaped += 1
        await session.commit()
    if reaped:
        logger.info("devices_reaped", count=reaped)
    return {"reaped": reaped}
