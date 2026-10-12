from __future__ import annotations

import json
import time
from typing import Any

import openai
from openai import AsyncOpenAI

from app.core.config import settings
from app.infra.embeddings.base import EmbeddingProvider
from app.infra.llm.base import LLMMessage, LLMProvider, LLMResponse, ToolCallRequest, ToolSpec, Usage
from app.infra.llm.errors import LLMError


class OpenAIProvider(LLMProvider):
    """OpenAI Chat Completions with function calling.

    Retries with exponential backoff are delegated to the official SDK (`max_retries`),
    which only retries connection errors, 408/409/429 and 5xx.
    """

    name = "openai"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        max_output_tokens: int,
        timeout: float,
        max_retries: int,
        base_url: str | None = None,
        embedder: EmbeddingProvider | None = None,
        client: AsyncOpenAI | None = None,
    ) -> None:
        super().__init__(model, embedder)
        if client is None and not api_key:
            raise LLMError("OPENAI_API_KEY is not configured")
        self._client = client or AsyncOpenAI(
            api_key=api_key, base_url=base_url, timeout=timeout, max_retries=max_retries
        )
        self._max_tokens = max_output_tokens

    async def generate_with_tools(
        self, messages: list[LLMMessage], tools: list[ToolSpec], *, max_tokens: int | None = None
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [self._to_wire(m) for m in messages],
            "max_completion_tokens": max_tokens or self._max_tokens,
        }
        if _is_reasoning_model(self.model):
            kwargs["max_completion_tokens"] += settings.llm_reasoning_extra_tokens
            kwargs["reasoning_effort"] = settings.llm_reasoning_effort
        if tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {"name": t.name, "description": t.description, "parameters": t.input_schema},
                }
                for t in tools
            ]
            kwargs["tool_choice"] = "auto"
        started = time.perf_counter()
        try:
            resp = await self._client.chat.completions.create(**kwargs)
        except (
            openai.RateLimitError,
            openai.APIConnectionError,
            openai.APITimeoutError,
            openai.InternalServerError,
        ) as exc:
            raise LLMError(f"OpenAI transient error: {type(exc).__name__}", retryable=True) from exc
        except openai.APIError as exc:
            # Provider reason (e.g. "credit balance is too low") goes to internal logs only; users get a fallback.
            reason = str(getattr(exc, "message", "") or exc)[:300]
            raise LLMError(f"OpenAI error: {type(exc).__name__}: {reason}") from exc

        choice = resp.choices[0]
        calls: list[ToolCallRequest] = []
        for tc in choice.message.tool_calls or []:
            if getattr(tc, "type", "function") != "function":
                continue
            raw = tc.function.arguments or "{}"
            try:
                args = json.loads(raw)
                if not isinstance(args, dict):
                    raise ValueError
                calls.append(ToolCallRequest(id=tc.id, name=tc.function.name, arguments=args))
            except ValueError:
                calls.append(ToolCallRequest(id=tc.id, name=tc.function.name, raw_arguments=raw[:2000]))
        usage = Usage(
            input_tokens=getattr(resp.usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(resp.usage, "completion_tokens", 0) or 0,
        )
        return LLMResponse(
            text=choice.message.content or "",
            tool_calls=calls,
            usage=usage,
            model=resp.model or self.model,
            provider=self.name,
            stop_reason=choice.finish_reason,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    @staticmethod
    def _to_wire(m: LLMMessage) -> dict[str, Any]:
        if m.role == "tool":
            return {"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content}
        if m.role == "assistant" and m.tool_calls:
            return {
                "role": "assistant",
                "content": m.content or None,
                "tool_calls": [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": c.raw_arguments or json.dumps(c.arguments)},
                    }
                    for c in m.tool_calls
                ],
            }
        if m.role == "user" and m.images:
            parts: list[dict[str, Any]] = [{"type": "text", "text": m.content or "(image)"}]
            parts += [
                {"type": "image_url", "image_url": {"url": f"data:{img.mime_type};base64,{img.data_base64}"}}
                for img in m.images
            ]
            return {"role": "user", "content": parts}
        return {"role": m.role, "content": m.content}


def _is_reasoning_model(model: str) -> bool:
    name = model.lower().split("/")[-1]
    return name.startswith(("gpt-5", "o1", "o3", "o4"))
