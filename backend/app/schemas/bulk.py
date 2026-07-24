"""Bulk job schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class BulkRecipient(BaseModel):
    to: str
    variables: dict[str, str] = Field(default_factory=dict)


class BulkTemplate(BaseModel):
    text: str = Field(min_length=1, description="Message body; use {{var}} placeholders")


class BulkJobCreate(BaseModel):
    device_id: uuid.UUID
    name: str = Field(min_length=1, max_length=160)
    template: BulkTemplate
    # 12/min ≈ one message every 5s. Deliberately conservative: unofficial WhatsApp clients get
    # numbers banned on "obvious automation" volume, so the default favours surviving over throughput.
    rate_per_min: int = Field(default=12, ge=1, le=6000)
    recipients: list[BulkRecipient] = Field(min_length=1, max_length=100_000)


class BulkJobPublic(ORMModel):
    id: uuid.UUID
    device_id: uuid.UUID
    name: str
    status: str
    total: int
    processed: int
    succeeded: int
    failed: int
    rate_per_min: int
    progress_pct: float = 0.0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


class BulkJobItemPublic(ORMModel):
    id: uuid.UUID
    to: str
    status: str
    message_id: uuid.UUID | None = None
    error: str | None = None
    attempt: int
    processed_at: datetime | None = None


class CsvValidationResult(BaseModel):
    valid: bool
    row_count: int
    columns: list[str]
    errors: list[str] = []
    sample: list[dict] = []
