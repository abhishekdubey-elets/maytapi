"""Cheap token estimation used for context budgeting.

A ~4 characters/token heuristic is deliberately conservative and dependency-free
(no tokenizer downloads at runtime). Authoritative counts come from provider usage.
"""

from __future__ import annotations

from app.infra.llm.base import LLMMessage


def estimate_tokens(text: str | None) -> int:
    if not text:
        return 0
    return len(text) // 4 + 1


def estimate_message_tokens(message: LLMMessage) -> int:
    tokens = 4 + estimate_tokens(message.content)
    tokens += sum(estimate_tokens(str(c.arguments)) + 10 for c in message.tool_calls)
    tokens += 800 * len(message.images)  # rough per-image cost
    return tokens
