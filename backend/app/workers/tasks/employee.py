"""AI employee background tasks (queue ``employee``)."""

from __future__ import annotations

import uuid

from app.core.logging import get_logger
from app.db.session import session_scope
from app.workers.celery_app import celery, run_async

logger = get_logger("employee_worker")

_RETRY = {
    "autoretry_for": (ConnectionError, OSError),
    "retry_backoff": True,
    "retry_backoff_max": 60,
    "max_retries": 3,
    "acks_late": True,
}


@celery.task(name="employee.handle_inbound", **_RETRY)
def handle_inbound(event_id: str) -> str:
    return run_async(_handle_inbound(event_id))


@celery.task(name="employee.summarize_conversation", **_RETRY)
def summarize_conversation(conversation_id: str, final: bool = False) -> bool:
    return run_async(_summarize(conversation_id, final))


async def _handle_inbound(event_id: str) -> str:
    from app.channels.base import ChannelSendError
    from app.db.uow import UnitOfWork
    from app.services.employee.inbound import EmployeeInboundService

    try:
        async with session_scope() as session:
            return await EmployeeInboundService(UnitOfWork(session)).handle(uuid.UUID(event_id))
    except ChannelSendError as exc:
        # Retryable send failures propagate as ConnectionError so the task's autoretry/backoff applies.
        raise ConnectionError(str(exc)) from exc


async def _summarize(conversation_id: str, final: bool) -> bool:
    from app.db.uow import UnitOfWork
    from app.services.employee.memory import summarize_conversation as summarize

    async with session_scope() as session:
        return await summarize(UnitOfWork(session), uuid.UUID(conversation_id), final=final)
