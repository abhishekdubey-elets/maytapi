"""Enqueue agent background jobs.

Production sends Celery tasks (queue ``agent``). Tests swap in a recorder with :func:`set_dispatcher` and drain
it explicitly, so the pipeline is exercised end to end without a broker.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.core.logging import get_logger

logger = get_logger("agent.jobs")

Dispatcher = Callable[[str, dict[str, Any]], None]
_dispatcher: Dispatcher | None = None


def set_dispatcher(dispatcher: Dispatcher | None) -> None:
    global _dispatcher
    _dispatcher = dispatcher


def enqueue(job: str, **kwargs: Any) -> None:
    """Fire-and-forget. A broker outage is logged; the periodic sweeper picks up unanswered messages.

    ``job`` is a short name in the ``agent`` namespace (``handle_inbound``) or a full task name
    (``employee.handle_inbound``).
    """
    if _dispatcher is not None:
        _dispatcher(job, kwargs)
        return
    try:
        from app.workers.celery_app import celery

        celery.send_task(job if "." in job else f"agent.{job}", kwargs=kwargs)
    except Exception as exc:
        logger.warning("agent_enqueue_failed", job=job, error=str(exc))
