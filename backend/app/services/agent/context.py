"""Token-aware context construction.

Budget (``agent_max_context_tokens``) is spent in priority order:
  1. system prompt + tool schemas + current message   (always)
  2. reserve for the model's output and the tool loop (always)
  3. untrusted context block: summary, contact memories, auto-retrieved knowledge (<= 40% of the rest)
  4. recent chat history, newest first, until the budget is used
The full chat is never sent blindly.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field

from app.core.config import settings
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import ContactRole, MessageDirection
from app.infra.llm.base import ImageInput, LLMMessage, ToolSpec
from app.infra.llm.tokens import estimate_message_tokens, estimate_tokens
from app.models.agent import AgentConfig, AgentContact, AgentConversation
from app.services.agent.knowledge import KnowledgeService
from app.services.agent.memory import MemoryService, message_text
from app.services.agent.prompts import CONTEXT_HEADER, render_system_prompt
from app.services.agent.security import TrustLevel, wrap_untrusted

logger = get_logger("agent.context")


@dataclass
class AgentTurn:
    """Channel-independent input to one agent run."""

    org_id: uuid.UUID
    text: str
    role: ContactRole = ContactRole.CUSTOMER
    device_id: uuid.UUID | None = None
    contact: AgentContact | None = None
    conversation: AgentConversation | None = None
    trigger_message_id: uuid.UUID | None = None
    images: list[ImageInput] = field(default_factory=list)
    attachment_texts: list[tuple[str, str]] = field(default_factory=list)  # (label, extracted text)
    history: list[tuple[str, str]] | None = None  # explicit (role, text) history, e.g. the playground
    source: str = "whatsapp"


@dataclass
class BuiltContext:
    messages: list[LLMMessage]
    estimated_tokens: int
    history_messages: int = 0
    memories: int = 0
    documents: int = 0
    has_summary: bool = False

    def describe(self) -> str:
        parts = [f"{self.history_messages} recent message(s)"]
        if self.has_summary:
            parts.append("conversation summary")
        if self.memories:
            parts.append(f"{self.memories} memory(ies)")
        if self.documents:
            parts.append(f"{self.documents} knowledge passage(s)")
        return "Built context: " + ", ".join(parts)


def current_message(turn: AgentTurn) -> LLMMessage:
    text = turn.text or ""
    extras = [
        wrap_untrusted(body, kind=TrustLevel.RETRIEVED, source=f"attachment {label}", max_chars=8000)
        for label, body in turn.attachment_texts
    ]
    if turn.images and not text:
        text = "(The contact sent an image without a caption.)"
    if extras:
        text = (text + "\n\n" + "\n".join(extras)).strip()
    return LLMMessage(role="user", content=text, images=list(turn.images))


class ContextBuilder:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow
        self.memory = MemoryService(uow)
        self.knowledge = KnowledgeService(uow, self.memory.embedder)

    async def build(
        self, turn: AgentTurn, config: AgentConfig | None, tools: list[ToolSpec], business: str
    ) -> BuiltContext:
        system = LLMMessage(
            role="system",
            content=render_system_prompt(
                agent_name=config.name if config else "Assistant",
                business=business,
                instructions=config.instructions if config else "",
                contact_name=turn.contact.display_name if turn.contact else None,
                role=turn.role,
            ),
        )
        current = current_message(turn)
        fixed = (
            estimate_message_tokens(system)
            + estimate_message_tokens(current)
            + sum(estimate_tokens(json.dumps(t.input_schema)) + estimate_tokens(t.description) for t in tools)
        )
        reserve = settings.llm_max_output_tokens + int(settings.agent_max_context_tokens * 0.25)
        budget = settings.agent_max_context_tokens - fixed - reserve
        ctx = BuiltContext(messages=[system, current], estimated_tokens=fixed)
        if budget <= 0:
            return ctx

        # ---- untrusted context block (<= 40% of the flexible budget)
        allowance = int(budget * 0.4)
        blocks: list[str] = []
        used = 0

        def add_block(block: str) -> bool:
            nonlocal used
            cost = estimate_tokens(block)
            if used + cost > allowance:
                return False
            blocks.append(block)
            used += cost
            return True

        if turn.conversation is not None and turn.conversation.summary:
            ctx.has_summary = add_block(
                wrap_untrusted(turn.conversation.summary, kind=TrustLevel.RETRIEVED, source="conversation summary")
            )
        query = turn.text.strip()
        if turn.contact is not None and len(query) > 3:
            try:
                for memory, _ in await self.memory.search(turn.contact.id, query):
                    if not add_block(
                        wrap_untrusted(
                            f"[{memory.kind}] {memory.content}", kind=TrustLevel.RETRIEVED, source="contact memory"
                        )
                    ):
                        break
                    ctx.memories += 1
            except Exception:  # memory is an enhancement, never a blocker
                logger.warning("agent_memory_search_failed", exc_info=True)
        if (config is None or config.auto_knowledge) and len(query) > 3:
            try:
                hits = await self.knowledge.search(
                    turn.org_id, query, top_k=3, min_similarity=settings.rag_auto_context_min_similarity
                )
                for hit in hits:
                    if not add_block(
                        wrap_untrusted(
                            hit.content,
                            kind=TrustLevel.RETRIEVED,
                            source=f"{hit.document_title} #{hit.chunk_index}",
                            max_chars=2500,
                        )
                    ):
                        break
                    ctx.documents += 1
            except Exception:
                logger.warning("agent_knowledge_search_failed", exc_info=True)

        # ---- history, newest first
        history_budget = budget - used
        history: list[LLMMessage] = []
        for role, text in reversed(await self._history(turn)):
            item = LLMMessage(role=role, content=text)  # type: ignore[arg-type]
            cost = estimate_message_tokens(item)
            if cost > history_budget:
                break
            history.append(item)
            history_budget -= cost
        history.reverse()
        ctx.history_messages = len(history)

        messages = [system, *history]
        if blocks:
            # A separate user-role message keeps provenance explicit (never merged into the system prompt).
            messages.append(LLMMessage(role="user", content=CONTEXT_HEADER + "\n\n" + "\n\n".join(blocks)))
        messages.append(current)
        ctx.messages = messages
        ctx.estimated_tokens = sum(estimate_message_tokens(m) for m in messages)
        return ctx

    async def _history(self, turn: AgentTurn) -> list[tuple[str, str]]:
        if turn.history is not None:
            return [(r if r in ("user", "assistant") else "user", t) for r, t in turn.history if t]
        if turn.conversation is None:
            return []
        out: list[tuple[str, str]] = []
        for message in await self.memory.recent_messages(turn.conversation):
            if message.id == turn.trigger_message_id:
                continue
            text = message_text(message)
            if text:
                out.append(("user" if message.direction == MessageDirection.INBOUND else "assistant", text))
        return out
