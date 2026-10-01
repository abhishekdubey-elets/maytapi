from __future__ import annotations

from app.core.config import settings
from app.infra.embeddings.base import EmbeddingProvider

_embedder: EmbeddingProvider | None = None


def get_embedding_provider() -> EmbeddingProvider:
    global _embedder
    if _embedder is None:
        from app.infra.embeddings.providers import HashingEmbeddingProvider, OpenAIEmbeddingProvider

        if settings.embedding_provider == "openai":
            _embedder = OpenAIEmbeddingProvider(
                api_key=settings.openai_api_key,
                model=settings.embedding_model,
                dimensions=settings.embedding_dimensions,
                base_url=settings.openai_base_url,
                max_retries=settings.llm_max_retries,
            )
        else:
            _embedder = HashingEmbeddingProvider(settings.embedding_dimensions)
    return _embedder


def set_embedding_provider(provider: EmbeddingProvider | None) -> None:
    global _embedder
    _embedder = provider
