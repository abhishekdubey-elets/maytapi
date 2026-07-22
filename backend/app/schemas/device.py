"""Device schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class DeviceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class DeviceUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)


class DevicePublic(ORMModel):
    id: uuid.UUID
    name: str
    phone_number: str | None = None
    wa_jid: str | None = None
    status: str
    meta: dict = {}
    last_seen_at: datetime | None = None
    created_at: datetime


class DeviceStatusResponse(BaseModel):
    device_id: uuid.UUID
    status: str
    phone: str | None = None
    last_seen_at: datetime | None = None


class QrResponse(BaseModel):
    device_id: uuid.UUID
    status: str
    qr: str | None = None
    qr_svg: str | None = None
    expires_in: int | None = None
    message: str | None = None
