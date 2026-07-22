"""Organization and membership schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import ORMModel


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(default=None, max_length=80)


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    billing_email: EmailStr | None = None
    settings: dict | None = None


class OrganizationPublic(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    billing_email: str | None = None
    status: str
    created_at: datetime


class InvitationCreate(BaseModel):
    email: EmailStr
    role: str = Field(default="member")


class InvitationPublic(ORMModel):
    id: uuid.UUID
    email: str
    status: str
    expires_at: datetime
    created_at: datetime


class MemberPublic(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str
    status: str
    joined_at: datetime


class MemberUpdate(BaseModel):
    role: str


class RolePublic(ORMModel):
    id: uuid.UUID
    name: str
    is_system: bool
    permissions: list[str] = []
