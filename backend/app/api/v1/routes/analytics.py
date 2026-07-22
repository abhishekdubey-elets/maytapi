"""Analytics and usage routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.deps import OrgContext, get_uow, require_any
from app.db.uow import UnitOfWork
from app.domain.permissions import Permission
from app.schemas.analytics import OverviewResponse, TimeseriesResponse, UsageResponse
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/analytics", tags=["analytics"])
usage_router = APIRouter(prefix="/usage", tags=["analytics"])


@router.get("/overview", response_model=OverviewResponse)
async def overview(
    ctx: OrgContext = Depends(require_any(Permission.ANALYTICS_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> OverviewResponse:
    return await AnalyticsService(uow).overview(ctx.org_id)


@router.get("/timeseries", response_model=TimeseriesResponse)
async def timeseries(
    ctx: OrgContext = Depends(require_any(Permission.ANALYTICS_READ)),
    uow: UnitOfWork = Depends(get_uow),
    metric: str = Query(default="messages_sent"),
    days: int = Query(default=30, ge=1, le=365),
) -> TimeseriesResponse:
    return await AnalyticsService(uow).timeseries(ctx.org_id, metric=metric, days=days)


@usage_router.get("", response_model=UsageResponse)
async def usage(
    ctx: OrgContext = Depends(require_any(Permission.USAGE_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> UsageResponse:
    return await AnalyticsService(uow).usage(ctx.org_id)
