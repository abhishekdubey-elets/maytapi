"""Usage rollups — recomputes storage-bytes usage per org (message counts are metered inline)."""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select

from app.db.session import session_scope
from app.domain.enums import UsageMetric
from app.workers.celery_app import celery, run_async


@celery.task(name="usage.rollup")
def rollup_usage() -> dict:
    return run_async(_rollup())


async def _rollup() -> dict:
    from app.db.uow import UnitOfWork
    from app.models.message import Media

    async with session_scope() as session:
        # Total stored bytes per organization → today's storage_bytes usage row.
        stmt = select(Media.organization_id, func.coalesce(func.sum(Media.size_bytes), 0)).group_by(
            Media.organization_id
        )
        rows = (await session.execute(stmt)).all()
        uow = UnitOfWork(session)
        today = date.today()
        for org_id, total in rows:
            # Upsert absolute value (set, not increment) for the storage gauge.
            existing = await uow.usage.list_for_period(org_id, today, today, UsageMetric.STORAGE_BYTES)
            if existing:
                existing[0].value = int(total)
            else:
                await uow.usage.increment(
                    organization_id=org_id, day=today, metric=UsageMetric.STORAGE_BYTES, amount=int(total)
                )
        await session.commit()
        return {"orgs": len(rows)}
