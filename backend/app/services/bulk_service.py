"""Bulk messaging job service — create (from JSON or CSV), control (pause/resume/cancel), and CSV validation."""

from __future__ import annotations

import csv
import io
import uuid

from app.core.errors import ConflictError, NotFoundError, QueueUnavailableError
from app.core.logging import get_logger
from app.core.utils import normalize_phone
from app.db.uow import UnitOfWork
from app.domain.enums import BulkJobStatus
from app.models.bulk import BulkJob, BulkJobItem
from app.schemas.bulk import BulkJobCreate, BulkRecipient, CsvValidationResult

logger = get_logger("bulk")

TO_COLUMNS = ("to", "phone", "number", "msisdn", "recipient")


class BulkService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    async def create_job(
        self, *, organization_id: uuid.UUID, actor_user_id: uuid.UUID | None, data: BulkJobCreate
    ) -> BulkJob:
        device = await self.uow.devices.get_for_org(data.device_id, organization_id)
        if device is None:
            raise NotFoundError("Device not found")

        job = BulkJob(
            organization_id=organization_id,
            device_id=data.device_id,
            created_by=actor_user_id,
            name=data.name,
            status=BulkJobStatus.PENDING,
            total=len(data.recipients),
            rate_per_min=data.rate_per_min,
            # mode="json" is required, not cosmetic: the column is JSONB and a media template
            # carries a UUID media_id, which the plain dump leaves as a UUID object and json.dumps
            # then rejects. exclude_none keeps legacy text-only templates byte-identical.
            template=data.template.model_dump(mode="json", exclude_none=True),
        )
        self.uow.bulk_jobs.add(job)
        await self.uow.flush()

        items = [
            BulkJobItem(job_id=job.id, organization_id=organization_id, to=r.to, variables=r.variables)
            for r in data.recipients
        ]
        await self.uow.bulk_items.bulk_insert(items)
        self.uow.audit.record(
            action="bulk.create",
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            target_type="bulk_job",
            target_id=str(job.id),
            metadata={"total": job.total},
        )
        await self.uow.commit()
        await self._enqueue(job, revert_to=BulkJobStatus.FAILED)
        return job

    async def get_job(self, organization_id: uuid.UUID, job_id: uuid.UUID) -> BulkJob:
        return await self.uow.bulk_jobs.get_for_org_or_404(job_id, organization_id)

    async def list_jobs(self, organization_id: uuid.UUID) -> list[BulkJob]:
        return await self.uow.bulk_jobs.list_for_org(organization_id)

    async def pause(self, job: BulkJob) -> BulkJob:
        if job.status != BulkJobStatus.RUNNING and job.status != BulkJobStatus.PENDING:
            raise ConflictError(f"Cannot pause a {job.status} job")
        job.status = BulkJobStatus.PAUSED
        await self.uow.commit()
        return job

    async def resume(self, job: BulkJob) -> BulkJob:
        if job.status != BulkJobStatus.PAUSED:
            raise ConflictError(f"Cannot resume a {job.status} job")
        job.status = BulkJobStatus.RUNNING
        await self.uow.commit()
        await self._enqueue(job, revert_to=BulkJobStatus.PAUSED)
        return job

    async def cancel(self, job: BulkJob) -> BulkJob:
        if job.status in (BulkJobStatus.COMPLETED, BulkJobStatus.CANCELED):
            raise ConflictError(f"Job is already {job.status}")
        job.status = BulkJobStatus.CANCELED
        await self.uow.bulk_items.mark_skipped_for_job(job.id)
        await self.uow.commit()
        return job

    async def list_items(self, job_id: uuid.UUID, *, limit: int, cursor: str | None):
        return await self.uow.bulk_items.paginate_for_job(job_id, limit=limit, cursor=cursor)

    # ------------------------------------------------------------------ CSV
    @staticmethod
    def parse_csv(content: bytes) -> tuple[list[BulkRecipient], CsvValidationResult]:
        errors: list[str] = []
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            return [], CsvValidationResult(valid=False, row_count=0, columns=[], errors=["File is not UTF-8"])

        reader = csv.DictReader(io.StringIO(text))
        columns = [c.strip() for c in (reader.fieldnames or [])]
        to_col = next((c for c in columns if c.lower() in TO_COLUMNS), None)
        if to_col is None:
            errors.append(f"CSV must have a recipient column (one of: {', '.join(TO_COLUMNS)})")
            return [], CsvValidationResult(valid=False, row_count=0, columns=columns, errors=errors)

        recipients: list[BulkRecipient] = []
        sample: list[dict] = []
        for i, row in enumerate(reader, start=2):
            raw_to = (row.get(to_col) or "").strip()
            if not raw_to:
                errors.append(f"Row {i}: empty recipient")
                continue
            try:
                to = normalize_phone(raw_to)
            except ValueError:
                errors.append(f"Row {i}: invalid phone '{raw_to}'")
                continue
            variables = {k: (v or "") for k, v in row.items() if k and k != to_col}
            recipients.append(BulkRecipient(to=to, variables=variables))
            if len(sample) < 5:
                sample.append({"to": to, **variables})

        result = CsvValidationResult(
            valid=len(recipients) > 0,
            row_count=len(recipients),
            columns=columns,
            errors=errors[:50],
            sample=sample,
        )
        return recipients, result

    async def _enqueue(self, job: BulkJob, *, revert_to: BulkJobStatus) -> None:
        """Hand the job to the worker queue.

        A job that is persisted but never enqueued is invisible data loss: the caller sees a created
        campaign that will never send. So a broker failure is surfaced as 503 and the job is moved to
        ``revert_to`` (FAILED on create, PAUSED on resume) rather than being left in a state that
        claims work is in flight.
        """
        try:
            from app.workers.tasks.bulk import process_bulk_job

            process_bulk_job.delay(str(job.id))
        except Exception as exc:
            logger.error("bulk_enqueue_failed", job_id=str(job.id), error=str(exc))
            job.status = revert_to
            await self.uow.commit()
            raise QueueUnavailableError(
                "Job was saved but could not be queued for sending; no messages will go out."
            ) from exc
