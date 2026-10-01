"""LLM provider factory.

Providers are cached per (provider, model) so an org that overrides its model in the agent config gets its
own client while everyone else shares the platform default. Tests inject a provider with ``set_llm_override``.
"""

from __future__ import annotations

from app.core.config import settings
from app.infra.embeddings.factory import get_embedding_provider
from app.infra.llm.base import LLMProvider
from app.infra.llm.errors import LLMError

_cache: dict[tuple[str, str], LLMProvider] = {}
_override: LLMProvider | None = None

SUPPORTED_PROVIDERS = ("openai", "anthropic", "mock")


def default_model(provider: str) -> str:
    return {"openai": settings.openai_model, "anthropic": settings.anthropic_model, "mock": "mock-model"}[provider]


def get_llm(provider: str | None = None, model: str | None = None) -> LLMProvider:
    if _override is not None:
        return _override
    provider = provider or settings.llm_provider
    if provider not in SUPPORTED_PROVIDERS:
        raise LLMError(f"Unsupported LLM provider '{provider}'")
    if provider == "mock" and settings.env == "production":
        raise LLMError("The mock LLM provider is not allowed in production")
    model = model or default_model(provider)
    key = (provider, model)
    if key not in _cache:
        _cache[key] = _build(provider, model)
    return _cache[key]


def _build(provider: str, model: str) -> LLMProvider:
    embedder = get_embedding_provider()
    if provider == "openai":
        from app.infra.llm.openai_provider import OpenAIProvider

        return OpenAIProvider(
            api_key=settings.openai_api_key,
            model=model,
            base_url=settings.openai_base_url,
            max_output_tokens=settings.llm_max_output_tokens,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            embedder=embedder,
        )
    if provider == "anthropic":
        from app.infra.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider(
            api_key=settings.anthropic_api_key,
            model=model,
            max_output_tokens=settings.llm_max_output_tokens,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            embedder=embedder,
        )
    from app.infra.llm.mock_provider import MockProvider

    return MockProvider(model=model, embedder=embedder)


def set_llm_override(provider: LLMProvider | None) -> None:
    """Force every ``get_llm`` call to return ``provider`` (tests)."""
    global _override
    _override = provider
    _cache.clear()
