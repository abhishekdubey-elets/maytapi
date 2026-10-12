"""AI employee API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class EmployeeSettingsIn(BaseModel):
    enabled: bool = False
    instructions: str = Field("", max_length=4000, description="Org notes for the AI employee (processes, naming)")
    allowed_tools: list[str] | None = None
    llm_provider: Literal["openai", "anthropic", "mock"] | None = None
    model: str | None = Field(None, max_length=100)
    daily_token_limit: int | None = Field(None, ge=1_000, le=100_000_000)
    approval_policy: Literal["standard", "strict"] = "standard"
    memory_enabled: bool = True
    notifications_enabled: bool = False
    bridge_device_id: uuid.UUID | None = Field(
        None, description="QR-linked device to use as the AI employee's number (no Meta account needed)"
    )


class EmployeeSettingsOut(ORMModel):
    enabled: bool
    instructions: str
    allowed_tools: list[str] | None
    llm_provider: str | None
    model: str | None
    daily_token_limit: int | None
    approval_policy: str
    memory_enabled: bool
    notifications_enabled: bool
    bridge_device_id: uuid.UUID | None = None
    updated_at: datetime


class EmployeeDeviceOut(BaseModel):
    id: uuid.UUID
    name: str
    phone_number: str | None
    status: str


class EmployeeStatusOut(BaseModel):
    settings: EmployeeSettingsOut
    channel_configured: bool  # Meta Cloud API configured on this server
    whatsapp_number: str | None  # Cloud API number
    device: EmployeeDeviceOut | None = None  # QR-linked AI employee device, if chosen


class LinkCodeIn(BaseModel):
    """Invite one WhatsApp number. ``user_id``: the team member it acts as (default: you; others need agent:write)."""

    phone: str | None = Field(None, min_length=8, max_length=24)
    user_id: uuid.UUID | None = None


class LinkCodeOut(BaseModel):
    code: str
    expires_at: datetime
    instructions: str
    whatsapp_link: str | None
    phone: str | None = None
    acts_as: str | None = None
    share_text: str | None = None
    share_link: str | None = None


class InviteOut(BaseModel):
    id: uuid.UUID
    phone: str
    acts_as: str
    expires_at: datetime
    created_at: datetime


class IdentityOut(ORMModel):
    id: uuid.UUID
    user_id: uuid.UUID
    channel: str
    number: str  # masked
    display_name: str | None
    status: str
    linked_at: datetime
    last_seen_at: datetime | None


class EmployeeConversationOut(ORMModel):
    id: uuid.UUID
    user_id: uuid.UUID
    status: str
    title: str | None
    summary: str | None
    message_count: int
    last_message_at: datetime | None
    created_at: datetime


class EmployeeMessageOut(ORMModel):
    id: uuid.UUID
    role: str
    content: str
    delivery_status: str
    agent_run_id: uuid.UUID | None
    created_at: datetime


class EmployeeToolOut(BaseModel):
    name: str
    description: str
    risk_level: str
    required_permissions: list[str]
    enabled: bool
    you_can_use: bool


class EmployeePlaygroundIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)


class EmployeePlaygroundApproval(BaseModel):
    id: uuid.UUID
    code: str
    tool: str
    summary: str
    risk: str
    expires_at: datetime
    kind: str = "action"  # send_message -> the dashboard shows a Send / Don't send confirmation
    details: dict | None = None


class EmployeePlaygroundOut(BaseModel):
    reply: str
    run_id: uuid.UUID
    status: str
    tools_used: list[str]
    approval: EmployeePlaygroundApproval | None = None


class EmployeeDecisionIn(BaseModel):
    decision: Literal["approve", "reject"]


class EmployeeDecisionOut(BaseModel):
    ok: bool
    message: str
    status: str
