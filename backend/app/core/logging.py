"""Structured logging + request context.

Uses ``structlog`` to emit JSON logs in production and pretty console logs in development. A contextvar
carries the request id / org id / device id so every log line within a request is automatically correlated.
"""

from __future__ import annotations

import logging
import sys
from contextvars import ContextVar
from typing import Any

import structlog

from app.core.config import settings

# Correlation context shared across a request/task lifecycle.
_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_org_id: ContextVar[str | None] = ContextVar("org_id", default=None)
_user_id: ContextVar[str | None] = ContextVar("user_id", default=None)


def bind_context(
    *, request_id: str | None = None, org_id: str | None = None, user_id: str | None = None
) -> None:
    """Bind correlation ids for the current context."""
    if request_id is not None:
        _request_id.set(request_id)
    if org_id is not None:
        _org_id.set(org_id)
    if user_id is not None:
        _user_id.set(user_id)


def clear_context() -> None:
    _request_id.set(None)
    _org_id.set(None)
    _user_id.set(None)


def _inject_context(_: Any, __: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    if rid := _request_id.get():
        event_dict.setdefault("request_id", rid)
    if oid := _org_id.get():
        event_dict.setdefault("org_id", oid)
    if uid := _user_id.get():
        event_dict.setdefault("user_id", uid)
    return event_dict


def configure_logging() -> None:
    """Configure structlog + stdlib logging. Idempotent."""
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _inject_context,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    if settings.env in ("development", "test"):
        renderer: Any = structlog.dev.ConsoleRenderer(colors=settings.env == "development")
    else:
        renderer = structlog.processors.JSONRenderer()

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )

    # Route stdlib logging (uvicorn, sqlalchemy) through the same handler.
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level)
    for noisy in ("uvicorn.access", "sqlalchemy.engine", "botocore", "asyncio"):
        logging.getLogger(noisy).setLevel(max(level, logging.WARNING))


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a bound structlog logger."""
    return structlog.get_logger(name)  # type: ignore[return-value]
