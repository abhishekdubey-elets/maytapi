"""Bulk messaging job processor.

Processes one batch per invocation, then re-enqueues itself. Three deliberate anti-ban behaviours:

* **Per-message pacing** — messages are spaced individually rather than fired as a burst. A tight
  loop of 25 sends followed by a long idle is nothing like human traffic.
* **Jitter** — every wait and the batch size are randomised. A perfectly uniform cadence is one of
  the easiest automation fingerprints to spot.
* **Daily cap** — each device is held to ``settings.bulk_daily_cap_per_device`` outbound messages
  per UTC day; on reaching it the job defers rather than pushing on.

Pause/cancel are honored *between individual messages*, so a paced batch that runs for a minute
still stops promptly.
"""

from __future__ import annotations

import asyncio
import random
import uuid
from datetime import UTC, datetime, timedelta

from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import session_scope
from app.domain.enums import BulkItemStatus, BulkJobStatus
from app.schemas.message import SendMessageRequest
from app.workers.celery_app import celery, run_async

logger = get_logger("bulk_worker")

MAX_BATCH = 25
# Every delay is randomised by +/- this fraction of its nominal value.
JITTER = 0.35
# Batch size is drawn from [BATCH_MIN_FRACTION * ceiling, ceiling] so invocations differ in size.
BATCH_MIN_FRACTION = 0.6
# Once a device is capped, re-check no less often than this (bounds the countdown so a lost
# schedule costs at most an hour rather than a whole day).
CAP_RECHECK_MAX_SECONDS = 3600


def _jitter(seconds: float) -> float:
    """Randomise a delay by +/-JITTER.

    ``random`` is correct here: this is traffic shaping, not a security decision, so a CSPRNG would
    buy nothing.
    """
    return max(0.0, seconds * random.uniform(1 - JITTER, 1 + JITTER))  # noqa: S311


def _seconds_until_utc_midnight(now: datetime) -> int:
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1, int((tomorrow - now).total_seconds()))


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
            BulkJobStatus.PAUSED,
            BulkJobStatus.CANCELED,
            BulkJobStatus.COMPLETED,
            BulkJobStatus.FAILED,
        ):
            return {"stopped": job.status if job else "missing"}

        if job.status == BulkJobStatus.PENDING:
            job.status = BulkJobStatus.RUNNING
            job.started_at = datetime.now(UTC)

        # Nominal seconds between two messages; jitter is applied per wait.
        interval = 60.0 / max(1, job.rate_per_min)

        # --- daily cap -------------------------------------------------------------------
        cap = settings.bulk_daily_cap_per_device
        sent_today = await uow.messages.count_sent_today(job.device_id)
        allowance = cap - sent_today
        if allowance <= 0:
            await session.commit()
            delay = min(_seconds_until_utc_midnight(datetime.now(UTC)), CAP_RECHECK_MAX_SECONDS)
            logger.info(
                "bulk_daily_cap_reached",
                job_id=job_id,
                device_id=str(job.device_id),
                sent_today=sent_today,
                cap=cap,
                retry_in_seconds=delay,
            )
            process_bulk_job.apply_async((job_id,), countdown=delay)
            return {"deferred": "daily_cap", "sent_today": sent_today, "cap": cap}

        # --- batch sizing ----------------------------------------------------------------
        ceiling = max(1, min(MAX_BATCH, job.rate_per_min))
        low = max(1, int(ceiling * BATCH_MIN_FRACTION))
        batch_size = min(random.randint(low, ceiling), allowance)  # noqa: S311
        items = await uow.bulk_items.next_pending_batch(job.id, limit=batch_size)
        if not items:
            job.status = BulkJobStatus.COMPLETED
            job.finished_at = datetime.now(UTC)
            await session.commit()
            return {"completed": True, "processed": job.processed}

        service = MessageService(uow)
        processed_now = 0
        last_index = len(items) - 1

        for idx, item in enumerate(items):
            try:
                accepted = await _send_one(service, job, item)
                item.status = BulkItemStatus.SENT
                item.message_id = accepted.message_id
                job.succeeded += 1
            except Exception as exc:
                item.status = BulkItemStatus.FAILED
                item.error = str(exc)[:500]
                job.failed += 1
            item.attempt += 1
            item.processed_at = datetime.now(UTC)
            job.processed += 1
            processed_now += 1
            # Commit per message. A paced batch runs for ~a minute, so progress has to be durable
            # and visible as it happens instead of landing in one jump at the end.
            await session.commit()

            if idx == last_index:
                break

            # Pick up a pause/cancel issued mid-batch rather than making the operator wait it out.
            # expire_on_commit is off, so the status must be re-read explicitly.
            await session.refresh(job)
            if job.status != BulkJobStatus.RUNNING:
                logger.info("bulk_stopped_mid_batch", job_id=job_id, status=str(job.status))
                return {"stopped": str(job.status), "processed": job.processed}

            await asyncio.sleep(_jitter(interval))

        remaining = job.total - job.processed
        if remaining > 0 and job.status == BulkJobStatus.RUNNING:
            # Gap to the next message slot, jittered like the in-batch waits.
            process_bulk_job.apply_async((job_id,), countdown=max(1, round(_jitter(interval))))
        elif remaining <= 0:
            job.status = BulkJobStatus.COMPLETED
            job.finished_at = datetime.now(UTC)
            await session.commit()

        return {"processed_batch": processed_now, "total_processed": job.processed}


async def _send_one(service, job, item):
    """Dispatch a single recipient according to the job's template.

    Media is re-resolved on every send rather than baked into the job at creation time: a media_id
    yields a freshly presigned URL each call, so a campaign that spans days (or defers on the daily
    cap) never fails on an expired link.
    """
    from app.schemas.message import (
        SendAudioRequest,
        SendDocumentRequest,
        SendImageRequest,
        SendVideoRequest,
    )

    tmpl: dict = job.template or {}
    body = _render(tmpl.get("text") or "", item.variables)
    ref = f"bulk-{item.id}"
    media = tmpl.get("media")

    if not media:
        req = SendMessageRequest(device_id=job.device_id, to=item.to, text=body)
        return await service.send_text(job.organization_id, req, client_ref=ref)

    kind = tmpl.get("media_type")
    caption = body or None  # empty template text means "no caption", not an empty one
    common = {"device_id": job.device_id, "to": item.to, "media": media}

    if kind == "image":
        return await service.send_image(
            job.organization_id, SendImageRequest(**common, caption=caption), client_ref=ref
        )
    if kind == "video":
        return await service.send_video(
            job.organization_id, SendVideoRequest(**common, caption=caption), client_ref=ref
        )
    if kind == "audio":
        return await service.send_audio(job.organization_id, SendAudioRequest(**common), client_ref=ref)
    if kind == "document":
        return await service.send_document(
            job.organization_id,
            SendDocumentRequest(**common, caption=caption, filename=tmpl.get("filename")),
            client_ref=ref,
        )
    raise ValueError(f"unsupported bulk media_type: {kind!r}")


def _render(template: str, variables: dict) -> str:
    """Substitute ``{{var}}`` placeholders from the item's variables (missing → empty)."""

    class _Default(dict):
        def __missing__(self, key: str) -> str:
            return ""

    normalized = template.replace("{{", "{").replace("}}", "}")
    try:
        return normalized.format_map(_Default(**variables))
    except (ValueError, IndexError):
        return template
