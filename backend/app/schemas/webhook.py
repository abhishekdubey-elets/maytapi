"""Webhook endpoint and delivery schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, HttpUrl

from app.schemas.common import ORMModel


class WebhookEndpointCreate(BaseModel):
    url: HttpUrl
    events: list[str] = Field(default_factory=lambda: ["*"])
    secret: str | None = Field(default=None, min_length=16, max_length=255)


class WebhookEndpointUpdate(BaseModel):
    url: HttpUrl | None = None
    events: list[str] | None = None
    is_active: bool | None = None


class WebhookEndpointPublic(ORMModel):
    id: uuid.UUID
    url: str
    events: list[str]
    is_active: bool
    failure_count: int
    created_at: datetime


class WebhookEndpointCreated(WebhookEndpointPublic):
    secret: str  # returned once, on creation


class WebhookDeliveryPublic(ORMModel):
    id: uuid.UUID
    endpoint_id: uuid.UUID
    event_id: uuid.UUID
    attempt: int
    status: str
    response_status: int | None = None
    duration_ms: int | None = None
    next_retry_at: datetime | None = None
    delivered_at: datetime | None = None
    created_at: datetime
