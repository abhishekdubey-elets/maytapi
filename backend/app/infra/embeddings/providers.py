from __future__ import annotations

import hashlib
import math
import re

import openai
from openai import AsyncOpenAI

from app.infra.embeddings.base import EmbeddingProvider
from app.infra.llm.errors import LLMError

_WORD = re.compile(r"[a-z0-9]+")


class OpenAIEmbeddingProvider(EmbeddingProvider):
    name = "openai"
    _BATCH = 96

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        dimensions: int,
        base_url: str | None = None,
        max_retries: int = 3,
        client: AsyncOpenAI | None = None,
    ) -> None:
        if client is None and not api_key:
            raise LLMError("OPENAI_API_KEY is required for OpenAI embeddings")
        self.model = model
        self.dimensions = dimensions
        self._client = client or AsyncOpenAI(api_key=api_key, base_url=base_url, max_retries=max_retries)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self._BATCH):
            batch = [t.replace("\n", " ")[:8000] or " " for t in texts[i : i + self._BATCH]]
            try:
                resp = await self._client.embeddings.create(model=self.model, input=batch, dimensions=self.dimensions)
            except (
                openai.RateLimitError,
                openai.APIConnectionError,
                openai.APITimeoutError,
                openai.InternalServerError,
            ) as exc:
                raise LLMError(f"embedding transient error: {type(exc).__name__}", retryable=True) from exc
            except openai.APIError as exc:
                raise LLMError(f"embedding error: {type(exc).__name__}") from exc
            out.extend(d.embedding for d in sorted(resp.data, key=lambda d: d.index))
        return out


class HashingEmbeddingProvider(EmbeddingProvider):
    """Deterministic bag-of-words hashing embedder.

    Not semantic, but texts sharing words land close together, which makes RAG and
    memory tests meaningful without network access. Development/test only.
    """

    name = "mock"

    def __init__(self, dimensions: int) -> None:
        self.model = "hashing"
        self.dimensions = dimensions

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def _vec(self, text: str) -> list[float]:
        vec = [0.0] * self.dimensions
        for word in _WORD.findall(text.lower()):
            if len(word) < 3:
                continue
            h = int(hashlib.md5(word.encode(), usedforsecurity=False).hexdigest(), 16)
            vec[h % self.dimensions] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]
