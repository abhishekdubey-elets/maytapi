from __future__ import annotations

import time
from typing import Any

import anthropic
from anthropic import AsyncAnthropic

from app.infra.embeddings.base import EmbeddingProvider
from app.infra.llm.base import (
    LLMMessage,
    LLMProvider,
    LLMResponse,
    ToolCallRequest,
    ToolSpec,
    Usage,
    split_system,
)
from app.infra.llm.errors import LLMError


class AnthropicProvider(LLMProvider):
    """Anthropic Messages API with tool use.

    Differences from OpenAI handled here: the system prompt is a top-level field, tool
    results travel as `tool_result` blocks inside a *user* turn, and consecutive turns
    with the same role must be merged.
    """

    name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        max_output_tokens: int,
        timeout: float,
        max_retries: int,
        embedder: EmbeddingProvider | None = None,
        client: AsyncAnthropic | None = None,
    ) -> None:
        super().__init__(model, embedder)
        if client is None and not api_key:
            raise LLMError("ANTHROPIC_API_KEY is not configured")
        self._client = client or AsyncAnthropic(api_key=api_key, timeout=timeout, max_retries=max_retries)
        self._max_tokens = max_output_tokens

    async def generate_with_tools(
        self, messages: list[LLMMessage], tools: list[ToolSpec], *, max_tokens: int | None = None
    ) -> LLMResponse:
        system, rest = split_system(messages)
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens or self._max_tokens,
            "messages": self._to_wire(rest),
        }
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools
            ]
        started = time.perf_counter()
        try:
            resp = await self._client.messages.create(**kwargs)
        except (
            anthropic.RateLimitError,
            anthropic.APIConnectionError,
            anthropic.APITimeoutError,
            anthropic.InternalServerError,
        ) as exc:
            raise LLMError(f"Anthropic transient error: {type(exc).__name__}", retryable=True) from exc
        except anthropic.APIError as exc:
            # Provider reason (e.g. "credit balance is too low") goes to internal logs only; users get a fallback.
            reason = str(getattr(exc, "message", "") or exc)[:300]
            raise LLMError(f"Anthropic error: {type(exc).__name__}: {reason}") from exc

        text_parts: list[str] = []
        calls: list[ToolCallRequest] = []
        for block in resp.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                args = block.input if isinstance(block.input, dict) else {}
                calls.append(ToolCallRequest(id=block.id, name=block.name, arguments=args))
        return LLMResponse(
            text="\n".join(text_parts).strip(),
            tool_calls=calls,
            usage=Usage(input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens),
            model=resp.model or self.model,
            provider=self.name,
            stop_reason=resp.stop_reason,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    @staticmethod
    def _to_wire(messages: list[LLMMessage]) -> list[dict[str, Any]]:
        wire: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "tool":
                role = "user"
                blocks: list[dict[str, Any]] = [
                    {
                        "type": "tool_result",
                        "tool_use_id": m.tool_call_id,
                        "content": m.content,
                        **({"is_error": True} if m.is_error else {}),
                    }
                ]
            elif m.role == "assistant":
                role = "assistant"
                blocks = [{"type": "text", "text": m.content}] if m.content else []
                blocks += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments} for c in m.tool_calls]
            else:
                role = "user"
                blocks = [
                    {"type": "image", "source": {"type": "base64", "media_type": i.mime_type, "data": i.data_base64}}
                    for i in m.images
                ]
                blocks.append({"type": "text", "text": m.content or "(empty message)"})
            if not blocks:
                continue
            if wire and wire[-1]["role"] == role:
                wire[-1]["content"].extend(blocks)
            else:
                wire.append({"role": role, "content": blocks})
        # The conversation must open with a user turn.
        while wire and wire[0]["role"] != "user":
            wire.pop(0)
        return wire
