"""Bulk job and item repositories."""

from __future__ import annotations

import uuid

from sqlalchemy import select, update

from app.domain.enums import BulkItemStatus
from app.models.bulk import BulkJob, BulkJobItem
from app.repositories.base import OrgScopedRepository
from app.repositories.pagination import PageResult, keyset_paginate


class BulkJobRepository(OrgScopedRepository[BulkJob]):
    model = BulkJob

    async def list_for_org(self, organization_id: uuid.UUID) -> list[BulkJob]:
        stmt = (
            select(BulkJob)
            .where(BulkJob.organization_id == organization_id)
            .order_by(BulkJob.created_at.desc())
        )
        return list(await self._all(stmt))


class BulkJobItemRepository(OrgScopedRepository[BulkJobItem]):
    model = BulkJobItem

    async def next_pending_batch(self, job_id: uuid.UUID, *, limit: int) -> list[BulkJobItem]:
        stmt = (
            select(BulkJobItem)
            .where(BulkJobItem.job_id == job_id, BulkJobItem.status == BulkItemStatus.PENDING)
            .order_by(BulkJobItem.created_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list(await self._all(stmt))

    async def bulk_insert(self, items: list[BulkJobItem]) -> None:
        self.session.add_all(items)

    async def paginate_for_job(
        self, job_id: uuid.UUID, *, limit: int = 100, cursor: str | None = None
    ) -> PageResult[BulkJobItem]:
        stmt = select(BulkJobItem).where(BulkJobItem.job_id == job_id)
        return await keyset_paginate(self.session, stmt, BulkJobItem, limit=limit, cursor=cursor)

    async def mark_skipped_for_job(self, job_id: uuid.UUID) -> None:
        await self.session.execute(
            update(BulkJobItem)
            .where(BulkJobItem.job_id == job_id, BulkJobItem.status == BulkItemStatus.PENDING)
            .values(status=BulkItemStatus.SKIPPED)
        )
