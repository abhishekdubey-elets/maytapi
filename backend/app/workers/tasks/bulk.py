"""Bulk messaging job processor.

Processes a job one rate-limited batch per invocation, then re-enqueues itself with a countdown that honors
``rate_per_min``. Pause/cancel are honored between batches (a paused job simply stops re-enqueuing; resuming
re-triggers it), giving natural pause/resume/cancel semantics without a long-running worker.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime

from app.core.logging import get_logger
from app.db.session import session_scope
from app.domain.enums import BulkItemStatus, BulkJobStatus
from app.schemas.message import SendMessageRequest
from app.workers.celery_app import celery, run_async

logger = get_logger("bulk_worker")

MAX_BATCH = 25


@celery.task(name="bulk.process_job")
def process_bulk_job(job_id: str) -> dict:
    return run_async(_process(job_id))


async def _process(job_id: str) -> dict:
    from app.db.uow import UnitOfWork
    from app.services.message_service import MessageService

    async with session_scope() as session:
        uow = UnitOfWork(session)
        job = await uow.bulk_jobs.get(uuid.UUID(job_id))
        if job is None or job.status in (
            BulkJobStatus.PAUSED, BulkJobStatus.CANCELED, BulkJobStatus.COMPLETED, BulkJobStatus.FAILED
        ):
            return {"stopped": job.status if job else "missing"}

        if job.status == BulkJobStatus.PENDING:
            job.status = BulkJobStatus.RUNNING
            job.started_at = datetime.now(UTC)

        batch_size = max(1, min(MAX_BATCH, job.rate_per_min))
        items = await uow.bulk_items.next_pending_batch(job.id, limit=batch_size)
        if not items:
            job.status = BulkJobStatus.COMPLETED
            job.finished_at = datetime.now(UTC)
            await session.commit()
            return {"completed": True, "processed": job.processed}

        service = MessageService(uow)
        for item in items:
            text = _render(job.template.get("text", ""), item.variables)
            try:
                req = SendMessageRequest(device_id=job.device_id, to=item.to, text=text)
                accepted = await service.send_text(
                    job.organization_id, req, client_ref=f"bulk-{item.id}"
                )
                item.status = BulkItemStatus.SENT
                item.message_id = accepted.message_id
                job.succeeded += 1
            except Exception as exc:  # noqa: BLE001
                item.status = BulkItemStatus.FAILED
                item.error = str(exc)[:500]
                job.failed += 1
            item.attempt += 1
            item.processed_at = datetime.now(UTC)
            job.processed += 1
        await session.commit()

        # More to do? Re-enqueue honoring the rate limit.
        remaining = job.total - job.processed
        if remaining > 0 and job.status == BulkJobStatus.RUNNING:
            countdown = math.ceil(60 * len(items) / max(1, job.rate_per_min))
            process_bulk_job.apply_async((job_id,), countdown=countdown)
        elif remaining <= 0:
            job.status = BulkJobStatus.COMPLETED
            job.finished_at = datetime.now(UTC)
            await session.commit()

    return {"processed_batch": len(items), "total_processed": job.processed}


def _render(template: str, variables: dict) -> str:
    """Substitute ``{{var}}`` placeholders from the item's variables (missing → empty)."""
    class _Default(dict):
        def __missing__(self, key: str) -> str:  # noqa: D401
            return ""

    normalized = template.replace("{{", "{").replace("}}", "}")
    try:
        return normalized.format_map(_Default(**variables))
    except (ValueError, IndexError):
        return template
