"""Bulk job schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import ORMModel
from app.schemas.message import MediaInput

BulkMediaType = Literal["image", "video", "audio", "document"]


class BulkRecipient(BaseModel):
    to: str
    variables: dict[str, str] = Field(default_factory=dict)


class BulkTemplate(BaseModel):
    """What each recipient receives: a text body, or a media attachment with an optional caption."""

    text: str | None = Field(
        default=None,
        max_length=4096,
        description="Message body, or the caption when media is attached. Supports {{var}} placeholders.",
    )
    media: MediaInput | None = Field(
        default=None, description="Attachment. Use media_id (media library) or url — not base64."
    )
    media_type: BulkMediaType | None = Field(
        default=None, description="Required when media is set: image | video | audio | document."
    )
    filename: str | None = Field(default=None, max_length=255, description="Filename for document sends.")

    @model_validator(mode="after")
    def _check(self) -> BulkTemplate:
        if self.media is None:
            if not (self.text or "").strip():
                raise ValueError("text is required when no media is attached")
            return self
        if self.media_type is None:
            raise ValueError("media_type is required when media is attached")
        if self.media.base64 is not None:
            # _resolve_media stores a NEW Media row per send. In a bulk job that means one upload
            # per recipient — thousands of duplicate objects for a single campaign. Force callers
            # to upload once to the media library and reference it by id.
            raise ValueError(
                "base64 media is not supported for bulk jobs — upload it once via POST /media "
                "and reference the returned media_id"
            )
        return self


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
