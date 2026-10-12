"""LLM/embedding provider errors (internal - never shown to end users)."""

from __future__ import annotations


class LLMError(Exception):
    """A provider call failed. ``retryable`` marks rate limits, timeouts, connection errors and 5xx."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable
