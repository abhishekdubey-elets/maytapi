"""Notification queue processor — renders and sends queued transactional emails."""

from __future__ import annotations

from datetime import UTC, datetime

from app.core.logging import get_logger
from app.db.session import session_scope
from app.domain.enums import NotificationStatus
from app.infra.email import render, send_email
from app.workers.celery_app import celery, run_async

logger = get_logger("email_worker")


@celery.task(name="email.process_queue")
def process_notifications() -> dict:
    return run_async(_process())


@celery.task(name="email.send_now")
def send_now(to: str, template: str, context: dict) -> dict:
    rendered = render(template, context)
    run_async(send_email(to, rendered.subject, rendered.body))
    return {"sent": to}


async def _process() -> dict:
    from app.db.uow import UnitOfWork

    sent = 0
    failed = 0
    async with session_scope() as session:
        uow = UnitOfWork(session)
        queued = await uow.notifications.list_queued(limit=50)
        for note in queued:
            to = note.context.get("email")
            if not to and note.user_id:
                user = await uow.users.get(note.user_id)
                to = user.email if user else None
            if not to:
                note.status = NotificationStatus.FAILED
                failed += 1
                continue
            rendered = render(note.template, note.context)
            try:
                await send_email(to, rendered.subject, rendered.body)
                note.status = NotificationStatus.SENT
                note.sent_at = datetime.now(UTC)
                sent += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("notification_send_failed", id=str(note.id), error=str(exc))
                note.status = NotificationStatus.FAILED
                failed += 1
        await session.commit()
    return {"sent": sent, "failed": failed}
