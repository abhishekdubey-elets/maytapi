"""API key schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.domain.permissions import API_KEY_SCOPES
from app.schemas.common import ORMModel


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    scopes: list[str] = Field(default_factory=list)
    ip_allowlist: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=100_000)

    @field_validator("scopes")
    @classmethod
    def _valid_scopes(cls, v: list[str]) -> list[str]:
        invalid = [s for s in v if s not in API_KEY_SCOPES]
        if invalid:
            raise ValueError(f"invalid scopes: {invalid}")
        return v


class ApiKeyUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    scopes: list[str] | None = None
    ip_allowlist: list[str] | None = None
    expires_at: datetime | None = None
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=100_000)

    @field_validator("scopes")
    @classmethod
    def _valid_scopes(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        invalid = [s for s in v if s not in API_KEY_SCOPES]
        if invalid:
            raise ValueError(f"invalid scopes: {invalid}")
        return v


class ApiKeyPublic(ORMModel):
    id: uuid.UUID
    name: str
    prefix: str
    scopes: list[str]
    ip_allowlist: list[str]
    rate_limit_per_min: int | None = None
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    created_at: datetime


class ApiKeyCreated(ApiKeyPublic):
    secret: str  # full key, shown exactly once
