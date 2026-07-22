"""Usage record repository with atomic upsert-increment."""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models.usage import UsageRecord
from app.repositories.base import SQLAlchemyRepository


class UsageRepository(SQLAlchemyRepository[UsageRecord]):
    model = UsageRecord

    async def increment(
        self, *, organization_id: uuid.UUID, day: date, metric: str, amount: int = 1
    ) -> None:
        """Atomically add ``amount`` to a (org, day, metric) counter (INSERT ... ON CONFLICT DO UPDATE)."""
        stmt = (
            pg_insert(UsageRecord)
            .values(organization_id=organization_id, day=day, metric=metric, value=amount)
            .on_conflict_do_update(
                index_elements=["organization_id", "day", "metric"],
                set_={"value": UsageRecord.value + amount},
            )
        )
        await self.session.execute(stmt)

    async def list_for_period(
        self, organization_id: uuid.UUID, start: date, end: date, metric: str | None = None
    ) -> list[UsageRecord]:
        stmt = select(UsageRecord).where(
            UsageRecord.organization_id == organization_id,
            UsageRecord.day >= start,
            UsageRecord.day <= end,
        )
        if metric:
            stmt = stmt.where(UsageRecord.metric == metric)
        return list(await self._all(stmt.order_by(UsageRecord.day)))

    async def sum_metric(self, organization_id: uuid.UUID, start: date, end: date, metric: str) -> int:
        records = await self.list_for_period(organization_id, start, end, metric)
        return sum(r.value for r in records)
