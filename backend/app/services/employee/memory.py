"""Context compression for AI employee conversations (rolling summary, reusing the agent summary prompt)."""

from __future__ import annotations

import uuid

from app.core.config import settings
from app.db.uow import UnitOfWork
from app.infra.llm.base import LLMMessage
from app.infra.llm.factory import get_llm
from app.services.agent.memory import SUMMARY_PROMPT


async def summarize_conversation(uow: UnitOfWork, conversation_id: uuid.UUID, *, final: bool) -> bool:
    conversation = await uow.employee_conversations.get(conversation_id)
    if conversation is None:
        return False
    pending = await uow.employee_messages.recent(conversation.id, after=conversation.summary_through, limit=500)
    keep = 0 if final else 6
    if not pending or (not final and len(pending) < settings.agent_summary_trigger_messages):
        return False
    to_fold = pending[: len(pending) - keep] if keep else pending
    org_settings = await uow.employee_settings.get_by_org(conversation.organization_id)
    llm = get_llm(org_settings.llm_provider if org_settings else None, org_settings.model if org_settings else None)
    transcript = "\n".join(f"{'USER' if m.role == 'user' else 'AI EMPLOYEE'}: {m.content[:1500]}" for m in to_fold)
    resp = await llm.generate(
        [
            LLMMessage(role="system", content=SUMMARY_PROMPT),
            LLMMessage(
                role="user",
                content=(
                    f"PREVIOUS SUMMARY:\n{conversation.summary or '(none)'}\n\n"
                    f"NEW MESSAGES:\n<transcript>\n{transcript}\n</transcript>"
                ),
            ),
        ],
        max_tokens=400,
    )
    text = resp.text.strip()
    if text.upper().startswith("TITLE:"):
        first, _, rest = text.partition("\n")
        conversation.title = conversation.title or first.split(":", 1)[1].strip()[:200]
        text = rest.strip()
    conversation.summary = text or conversation.summary
    conversation.summary_through = to_fold[-1].created_at
    await uow.commit()
    return True
