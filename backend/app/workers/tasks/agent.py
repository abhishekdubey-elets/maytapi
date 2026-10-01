"""AI agent background tasks (queue ``agent``).

Every task is idempotent: ``handle_inbound`` is anchored on ``agent_run.trigger_message_id`` (unique) plus a
Redis lock, summarization folds only not-yet-summarized messages, embedding only fills missing vectors.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import session_scope
from app.workers.celery_app import celery, run_async

logger = get_logger("agent_worker")

# Retry only infrastructure blips; agent/tool failures are handled inside the run and never raise.
_RETRY = {
    "autoretry_for": (ConnectionError, OSError),
    "retry_backoff": True,
    "retry_backoff_max": 60,
    "max_retries": 3,
    "acks_late": True,
}


@celery.task(name="agent.handle_inbound", **_RETRY)
def handle_inbound(message_id: str) -> str:
    return run_async(_handle_inbound(message_id))


@celery.task(name="agent.summarize_conversation", **_RETRY)
def summarize_conversation(conversation_id: str, final: bool = False) -> bool:
    return run_async(_summarize(conversation_id, final))


@celery.task(name="agent.embed_document", **_RETRY)
def embed_document(document_id: str) -> str:
    return run_async(_embed(document_id))


@celery.task(name="agent.expire_approvals")
def expire_approvals() -> int:
    return run_async(_expire())


@celery.task(name="agent.archive_inactive")
def archive_inactive() -> int:
    return run_async(_archive())


async def _handle_inbound(message_id: str) -> str:
    from app.db.uow import UnitOfWork
    from app.services.agent.inbound import AgentInboundService

    async with session_scope() as session:
        outcome = await AgentInboundService(UnitOfWork(session)).handle(uuid.UUID(message_id))
    logger.info("agent_inbound_done", message_id=message_id, outcome=outcome)
    return outcome


async def _summarize(conversation_id: str, final: bool) -> bool:
    from app.db.uow import UnitOfWork
    from app.infra.llm.factory import get_llm
    from app.services.agent.memory import MemoryService

    async with session_scope() as session:
        uow = UnitOfWork(session)
        conversation = await uow.agent_conversations.get(uuid.UUID(conversation_id))
        if conversation is None:
            return False
        config = await uow.agent_configs.resolve(conversation.organization_id, conversation.device_id)
        llm = get_llm(config.llm_provider if config else None, config.model if config else None)
        return await MemoryService(uow).summarize(conversation, llm, final=final)


async def _embed(document_id: str) -> str:
    from app.db.uow import UnitOfWork
    from app.services.agent.knowledge import KnowledgeService

    async with session_scope() as session:
        uow = UnitOfWork(session)
        doc = await uow.knowledge_documents.get(uuid.UUID(document_id))
        if doc is None:
            return "missing"
        doc = await KnowledgeService(uow).embed_document(doc)
        return str(doc.status)


async def _expire() -> int:
    from app.db.uow import UnitOfWork
    from app.services.agent.approvals import ApprovalService

    async with session_scope() as session:
        return await ApprovalService(UnitOfWork(session)).expire_stale()


async def _archive() -> int:
    from app.db.uow import UnitOfWork
    from app.domain.enums import AgentConversationStatus
    from app.services.agent import jobs

    cutoff = datetime.now(UTC) - timedelta(hours=settings.agent_conversation_inactivity_hours)
    async with session_scope() as session:
        uow = UnitOfWork(session)
        stale = await uow.agent_conversations.list_inactive(cutoff)
        for conversation in stale:
            conversation.status = AgentConversationStatus.ARCHIVED
            conversation.closed_at = datetime.now(UTC)
        ids = [str(c.id) for c in stale]
    for cid in ids:
        jobs.enqueue("summarize_conversation", conversation_id=cid, final=True)
    return len(ids)
