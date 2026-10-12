"""Celery application: queues, routing, and the periodic (beat) schedule.

The broker/result backend come from settings (Redis by default; RabbitMQ via ``broker_url``). Tasks are
grouped onto dedicated queues so they can be scaled and rate-limited independently.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any, TypeVar

from celery import Celery
from celery.signals import worker_process_init

from app.core.config import settings
from app.core.logging import configure_logging, get_logger

logger = get_logger("worker")

celery = Celery("openmaytapi")
celery.conf.update(
    broker_url=settings.broker_url,
    result_backend=settings.result_backend,
    task_default_queue="default",
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=4,
    task_track_started=True,
    result_expires=3600,
    timezone="UTC",
    task_routes={
        "webhooks.*": {"queue": "webhooks"},
        "bulk.*": {"queue": "bulk"},
        "media.*": {"queue": "media"},
        "usage.*": {"queue": "usage"},
        "email.*": {"queue": "email"},
        "agent.*": {"queue": "agent"},
        "employee.*": {"queue": "employee"},
    },
    beat_schedule={
        "sweep-due-webhooks": {
            "task": "webhooks.sweep_due",
            "schedule": 30.0,
        },
        "rollup-usage": {
            "task": "usage.rollup",
            "schedule": 300.0,
        },
        "reap-stale-devices": {
            "task": "devices.reap_stale",
            "schedule": 60.0,
        },
        "process-notifications": {
            "task": "email.process_queue",
            "schedule": 15.0,
        },
        "agent-expire-approvals": {
            "task": "agent.expire_approvals",
            "schedule": 60.0,
        },
        "agent-archive-inactive": {
            "task": "agent.archive_inactive",
            "schedule": 900.0,
        },
    },
)


@worker_process_init.connect
def _init_worker(**_: object) -> None:
    configure_logging()


T = TypeVar("T")


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    """Run an async coroutine to completion inside a synchronous Celery task.

    Each task gets a fresh event loop and disposes the engine pool afterwards. asyncpg connections
    are bound to the loop that opened them, so a pooled connection left over from a previous task
    fails on the next one with "got Future attached to a different loop" -- the same hazard
    ``app.db.session`` already sidesteps under tests by using a NullPool.
    """
    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(coro)
    finally:
        try:
            from app.db.session import dispose_engine

            loop.run_until_complete(dispose_engine())
        except Exception as exc:  # pragma: no cover - best-effort cleanup
            logger.warning("engine_dispose_failed", error=str(exc))
        asyncio.set_event_loop(None)
        loop.close()


# Ensure task modules are imported so they register with the app. This MUST stay at the bottom:
# every task module does ``from app.workers.celery_app import celery, run_async``, so eager
# autodiscovery any earlier re-enters this half-initialised module and fails on ``run_async``.
celery.autodiscover_tasks(["app.workers.tasks"], force=True)
