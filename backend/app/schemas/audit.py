"""Audit log schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from app.schemas.common import ORMModel


class AuditLogPublic(ORMModel):
    id: uuid.UUID
    action: str
    actor_user_id: uuid.UUID | None = None
    target_type: str | None = None
    target_id: str | None = None
    ip: str | None = None
    user_agent: str | None = None
    metadata_: dict = {}
    created_at: datetime
