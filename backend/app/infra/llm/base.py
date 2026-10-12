"""Provider-neutral LLM contract.

The agent speaks only these types; each provider maps them to its own wire format.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.infra.embeddings.base import EmbeddingProvider


class ImageInput(BaseModel):
    mime_type: str
    data_base64: str


class ToolCallRequest(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    raw_arguments: str | None = None  # set when the model produced unparseable JSON


class LLMMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    images: list[ImageInput] = Field(default_factory=list)
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None  # tool name for role=tool
    is_error: bool = False


class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class LLMResponse(BaseModel):
    text: str = ""
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    model: str
    provider: str
    stop_reason: str | None = None
    latency_ms: int = 0


class LLMProvider(ABC):
    name: str

    def __init__(self, model: str, embedder: EmbeddingProvider | None = None) -> None:
        self.model = model
        self._embedder = embedder

    async def generate(self, messages: list[LLMMessage], *, max_tokens: int | None = None) -> LLMResponse:
        """Plain completion without tools."""
        return await self.generate_with_tools(messages, [], max_tokens=max_tokens)

    @abstractmethod
    async def generate_with_tools(
        self, messages: list[LLMMessage], tools: list[ToolSpec], *, max_tokens: int | None = None
    ) -> LLMResponse:
        """One model turn. May return text, tool calls, or both."""

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Embeddings are delegated to the configured EmbeddingProvider (Anthropic has no embedding API)."""
        if self._embedder is None:
            raise RuntimeError("No embedding provider configured")
        return await self._embedder.embed(texts)


def split_system(messages: list[LLMMessage]) -> tuple[str, list[LLMMessage]]:
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    return system, [m for m in messages if m.role != "system"]
