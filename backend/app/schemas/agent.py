"""AI agent API schemas. Responses expose safe execution metadata only - never prompts or model reasoning."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.domain.enums import ContactRole, ToolRisk
from app.schemas.common import ORMModel


# ---------------------------------------------------------------------------- config
class AgentConfigIn(BaseModel):
    enabled: bool = False
    name: str = Field("Assistant", min_length=1, max_length=80)
    instructions: str = Field("", max_length=8000, description="Business instructions: tone, policies, what you sell")
    llm_provider: Literal["openai", "anthropic", "mock"] | None = None
    model: str | None = Field(None, max_length=100)
    reply_in_groups: bool = False
    allowed_jids: list[str] = Field(default_factory=list, max_length=1000)
    blocked_jids: list[str] = Field(default_factory=list, max_length=1000)
    operator_jids: list[str] = Field(default_factory=list, max_length=100)
    enabled_tools: list[str] | None = None
    auto_knowledge: bool = True
    daily_token_limit: int | None = Field(None, ge=1_000, le=100_000_000)

    @field_validator("allowed_jids", "blocked_jids", "operator_jids")
    @classmethod
    def _clean_numbers(cls, v: list[str]) -> list[str]:
        out = []
        for item in v:
            item = item.strip().lstrip("+").replace(" ", "")
            if item:
                out.append(item[:64])
        return out


class AgentConfigOut(ORMModel):
    id: uuid.UUID
    device_id: uuid.UUID | None
    enabled: bool
    name: str
    instructions: str
    llm_provider: str | None
    model: str | None
    reply_in_groups: bool
    allowed_jids: list[str]
    blocked_jids: list[str]
    operator_jids: list[str]
    enabled_tools: list[str] | None
    auto_knowledge: bool
    daily_token_limit: int | None
    created_at: datetime
    updated_at: datetime


class AgentConfigBundle(BaseModel):
    default: AgentConfigOut | None
    overrides: list[AgentConfigOut]
    platform: dict[str, Any]


# ---------------------------------------------------------------------------- playground
class PlaygroundTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=4000)


class PlaygroundIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    history: list[PlaygroundTurn] = Field(default_factory=list, max_length=20)
    device_id: uuid.UUID | None = None
    role: ContactRole = ContactRole.CUSTOMER


class PlaygroundOut(BaseModel):
    reply: str
    run_id: uuid.UUID
    status: str
    tools_used: list[str]
    approval_id: uuid.UUID | None = None


# ---------------------------------------------------------------------------- contacts & conversations
class ContactOut(ORMModel):
    id: uuid.UUID
    device_id: uuid.UUID
    jid: str
    display_name: str | None
    is_blocked: bool
    paused_until: datetime | None
    pause_reason: str | None
    last_seen_at: datetime | None
    created_at: datetime


class ContactUpdate(BaseModel):
    is_blocked: bool | None = None
    pause_minutes: int | None = Field(None, ge=0, le=60 * 24 * 30, description="0 resumes the agent")
    display_name: str | None = Field(None, max_length=200)


class ConversationOut(ORMModel):
    id: uuid.UUID
    device_id: uuid.UUID
    contact_id: uuid.UUID
    chat_jid: str
    status: str
    title: str | None
    summary: str | None
    message_count: int
    last_message_at: datetime | None
    created_at: datetime
    contact_name: str | None = None


# ---------------------------------------------------------------------------- runs, steps, tools
class StepOut(ORMModel):
    id: uuid.UUID
    step_index: int
    step_type: str
    summary: str
    input_tokens: int
    output_tokens: int
    latency_ms: int | None
    meta: dict[str, Any]
    created_at: datetime


class ToolCallOut(ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    tool_name: str
    risk_level: str
    arguments: dict[str, Any]
    status: str
    result: dict[str, Any] | None
    error: str | None
    latency_ms: int | None
    created_at: datetime


class RunOut(ORMModel):
    id: uuid.UUID
    device_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    contact_id: uuid.UUID | None
    trigger_message_id: uuid.UUID | None
    reply_message_id: uuid.UUID | None
    source: str
    status: str
    provider: str
    model: str
    steps_count: int
    tool_calls_count: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost: float
    latency_ms: int | None
    error: str | None
    reply_text: str | None
    started_at: datetime
    finished_at: datetime | None


class RunDetail(RunOut):
    steps: list[StepOut] = []
    tool_calls: list[ToolCallOut] = []


class ToolInfo(BaseModel):
    name: str
    description: str
    risk_level: str
    allowed_roles: list[str]
    kind: Literal["builtin", "http"]
    available: bool
    enabled: bool
    input_schema: dict[str, Any]
    http_tool_id: uuid.UUID | None = None


class HttpToolIn(BaseModel):
    name: str = Field(..., pattern=r"^[a-z][a-z0-9_]{1,63}$")
    description: str = Field(..., min_length=10, max_length=2000)
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})
    url: str = Field(..., max_length=2000)
    risk_level: ToolRisk = ToolRisk.READ_ONLY
    allowed_roles: list[ContactRole] = Field(default_factory=lambda: [ContactRole.CUSTOMER, ContactRole.OPERATOR])
    timeout_seconds: float = Field(10.0, ge=1, le=30)
    enabled: bool = True


class HttpToolUpdate(BaseModel):
    description: str | None = Field(None, min_length=10, max_length=2000)
    input_schema: dict[str, Any] | None = None
    url: str | None = Field(None, max_length=2000)
    risk_level: ToolRisk | None = None
    allowed_roles: list[ContactRole] | None = None
    timeout_seconds: float | None = Field(None, ge=1, le=30)
    enabled: bool | None = None


class HttpToolOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str
    input_schema: dict[str, Any]
    url: str
    risk_level: str
    allowed_roles: list[str]
    timeout_seconds: float
    enabled: bool
    created_at: datetime


class HttpToolCreated(HttpToolOut):
    secret: str  # returned once, on creation - verify X-OM-Signature with it


# ---------------------------------------------------------------------------- approvals & knowledge
class ApprovalOut(ORMModel):
    id: uuid.UUID
    device_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    contact_id: uuid.UUID | None
    run_id: uuid.UUID | None
    requester_role: str
    tool_name: str
    arguments: dict[str, Any]
    summary: str
    code: str
    status: str
    expires_at: datetime
    decided_at: datetime | None
    decided_by: str | None
    result: dict[str, Any] | None
    created_at: datetime


class ApprovalDecisionOut(BaseModel):
    ok: bool
    message: str
    approval: ApprovalOut


class KnowledgeDocumentOut(ORMModel):
    id: uuid.UUID
    title: str
    filename: str | None
    mime_type: str | None
    source: str
    size_bytes: int
    status: str
    error: str | None
    chunk_count: int
    created_at: datetime


class KnowledgeSearchIn(BaseModel):
    query: str = Field(..., min_length=2, max_length=500)
    top_k: int = Field(5, ge=1, le=20)
    min_similarity: float | None = Field(None, ge=0, le=1)
