"""Analytics & usage schemas."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel


class OverviewResponse(BaseModel):
    messages_sent_today: int
    messages_received_today: int
    messages_sent_month: int
    active_devices: int
    total_devices: int
    webhook_deliveries_today: int
    api_requests_today: int
    error_rate: float


class TimeseriesPoint(BaseModel):
    day: date
    value: int


class TimeseriesResponse(BaseModel):
    metric: str
    points: list[TimeseriesPoint]


class UsageResponse(BaseModel):
    plan: str
    period_start: date
    period_end: date
    messages_used: int
    messages_included: int
    devices_used: int
    devices_limit: int
    team_used: int
    team_limit: int
    storage_bytes: int
    storage_limit: int
