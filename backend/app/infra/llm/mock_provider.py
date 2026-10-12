"""Deterministic provider for tests and for smoke-testing the WhatsApp pipeline without LLM keys.

Refused in production by `Settings`.
"""

from __future__ import annotations

import re
from collections import deque

from app.infra.embeddings.base import EmbeddingProvider
from app.infra.llm.base import LLMMessage, LLMProvider, LLMResponse, ToolSpec, Usage
from app.infra.llm.tokens import estimate_tokens

_GREETING = re.compile(r"^\s*(hi|hello|hey|hola|namaste|good (morning|afternoon|evening))\b", re.I)


class MockProvider(LLMProvider):
    name = "mock"

    def __init__(self, model: str = "mock-model", embedder: EmbeddingProvider | None = None) -> None:
        super().__init__(model, embedder)
        self.scripted: deque[LLMResponse] = deque()
        self.calls: list[tuple[list[LLMMessage], list[ToolSpec]]] = []

    def queue(self, *responses: LLMResponse) -> None:
        self.scripted.extend(responses)

    async def generate_with_tools(
        self, messages: list[LLMMessage], tools: list[ToolSpec], *, max_tokens: int | None = None
    ) -> LLMResponse:
        self.calls.append((list(messages), list(tools)))
        prompt_tokens = sum(estimate_tokens(m.content) for m in messages)
        if self.scripted:
            resp = self.scripted.popleft()
            if not resp.usage.input_tokens:
                resp.usage = Usage(input_tokens=prompt_tokens, output_tokens=estimate_tokens(resp.text) + 5)
            return resp
        last = messages[-1] if messages else LLMMessage(role="user", content="")
        if last.role == "tool":
            text = f"Here is what I found: {last.content[:500]}"
        elif _GREETING.match(last.content or ""):
            text = "Hello! How can I help you?"
        else:
            text = f"(mock) You said: {last.content[:500]}"
        return LLMResponse(
            text=text,
            usage=Usage(input_tokens=prompt_tokens, output_tokens=estimate_tokens(text)),
            model=self.model,
            provider=self.name,
            stop_reason="end_turn",
        )
