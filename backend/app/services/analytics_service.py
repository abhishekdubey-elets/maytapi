"""Analytics & usage service — aggregates usage records and live counts into dashboard tiles/series."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from app.db.uow import UnitOfWork
from app.domain.enums import MembershipStatus, UsageMetric
from app.schemas.analytics import (
    OverviewResponse,
    TimeseriesPoint,
    TimeseriesResponse,
    UsageResponse,
)


class AnalyticsService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    async def overview(self, organization_id: uuid.UUID) -> OverviewResponse:
        today = date.today()
        month_start = today.replace(day=1)
        u = self.uow.usage

        sent_today = await u.sum_metric(organization_id, today, today, UsageMetric.MESSAGES_SENT)
        recv_today = await u.sum_metric(organization_id, today, today, UsageMetric.MESSAGES_RECEIVED)
        sent_month = await u.sum_metric(organization_id, month_start, today, UsageMetric.MESSAGES_SENT)
        wh_today = await u.sum_metric(organization_id, today, today, UsageMetric.WEBHOOK_DELIVERIES)
        api_today = await u.sum_metric(organization_id, today, today, UsageMetric.API_REQUESTS)

        devices = await self.uow.devices.list_for_org(organization_id)
        active = sum(1 for d in devices if d.is_connected)

        return OverviewResponse(
            messages_sent_today=sent_today,
            messages_received_today=recv_today,
            messages_sent_month=sent_month,
            active_devices=active,
            total_devices=len(devices),
            webhook_deliveries_today=wh_today,
            api_requests_today=api_today,
            error_rate=0.0,
        )

    async def timeseries(
        self, organization_id: uuid.UUID, *, metric: str, days: int = 30
    ) -> TimeseriesResponse:
        end = date.today()
        start = end - timedelta(days=days - 1)
        records = await self.uow.usage.list_for_period(organization_id, start, end, metric)
        by_day = {r.day: r.value for r in records}
        points = [
            TimeseriesPoint(day=start + timedelta(days=i), value=by_day.get(start + timedelta(days=i), 0))
            for i in range(days)
        ]
        return TimeseriesResponse(metric=metric, points=points)

    async def usage(self, organization_id: uuid.UUID) -> UsageResponse:
        sub = await self.uow.subscriptions.get_for_org(organization_id)
        today = date.today()
        month_start = today.replace(day=1)
        messages_used = await self.uow.usage.sum_metric(
            organization_id, month_start, today, UsageMetric.MESSAGES_SENT
        )
        storage = await self.uow.usage.sum_metric(
            organization_id, today, today, UsageMetric.STORAGE_BYTES
        )
        devices = await self.uow.devices.count_active(organization_id)
        members = [
            m for m in await self.uow.memberships.list_for_org(organization_id)
            if m.status == MembershipStatus.ACTIVE
        ]
        plan = sub.plan if sub else None
        return UsageResponse(
            plan=plan.code if plan else "none",
            period_start=sub.current_period_start.date() if sub and sub.current_period_start else month_start,
            period_end=sub.current_period_end.date() if sub and sub.current_period_end else today,
            messages_used=messages_used,
            messages_included=plan.included_messages if plan else 0,
            devices_used=devices,
            devices_limit=plan.max_devices if plan else 0,
            team_used=len(members),
            team_limit=plan.max_team if plan else 0,
            storage_bytes=storage,
            storage_limit=plan.storage_bytes if plan else 0,
        )
