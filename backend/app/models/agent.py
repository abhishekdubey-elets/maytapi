"""AI agent models: configuration, contacts, conversations, execution trail, memory, knowledge base.

Every table is tenant-owned (``organization_id``) and read through org-scoped repositories. Chat transcripts
are *not* duplicated here: the platform's ``message`` table stays the single source of truth for what was
said, and agent rows link to it (``trigger_message_id`` / ``reply_message_id``).

Vector (HNSW) indexes are created in the migration only.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import settings
from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.domain.enums import (
    AgentConversationStatus,
    AgentRunStatus,
    ApprovalStatus,
    ContactRole,
    KnowledgeDocumentStatus,
    ToolRisk,
)

EMBED_DIM = settings.embedding_dimensions


def _org_fk() -> Mapped[uuid.UUID]:
    return mapped_column(PgUUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"), nullable=False)


class AgentConfig(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Agent behaviour for an org (``device_id`` NULL = org default) or one device (override)."""

    __tablename__ = "agent_config"
    __table_args__ = (
        UniqueConstraint("organization_id", "device_id", name="uq_agent_config_org_device"),
        # NULLs are distinct in a UNIQUE constraint, so the org default needs its own partial index.
        Index(
            "uq_agent_config_org_default",
            "organization_id",
            unique=True,
            postgresql_where=text("device_id IS NULL"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = _org_fk()
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("device.id", ondelete="CASCADE"), nullable=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False, default="Assistant")
    # Tenant-authored business instructions ("developer instructions"): tone, policies, what the business does.
    instructions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    llm_provider: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    reply_in_groups: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allowed_jids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)  # empty = everyone
    blocked_jids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    operator_jids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    enabled_tools: Mapped[list | None] = mapped_column(JSONB, nullable=True)  # None = all default tools
    auto_knowledge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    daily_token_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AgentContact(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A WhatsApp counterpart as seen by one device."""

    __tablename__ = "agent_contact"
    __table_args__ = (UniqueConstraint("device_id", "jid", name="uq_agent_contact_device_jid"),)

    organization_id: Mapped[uuid.UUID] = _org_fk()
    device_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("device.id", ondelete="CASCADE"), nullable=False, index=True
    )
    jid: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pause_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    profile: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class AgentConversation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A bounded episode of a chat. Messages are the platform ``message`` rows of this chat since ``created_at``."""

    __tablename__ = "agent_conversation"
    __table_args__ = (Index("ix_agent_conversation_contact_status", "contact_id", "status"),)

    organization_id: Mapped[uuid.UUID] = _org_fk()
    device_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("device.id", ondelete="CASCADE"), nullable=False, index=True
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_contact.id", ondelete="CASCADE"), nullable=False
    )
    chat_jid: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[AgentConversationStatus] = mapped_column(
        String(20), nullable=False, default=AgentConversationStatus.ACTIVE
    )
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    contact: Mapped[AgentContact] = relationship(lazy="selectin")


class AgentRun(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agent_run"
    __table_args__ = (Index("ix_agent_run_org_started", "organization_id", "started_at"),)

    organization_id: Mapped[uuid.UUID] = _org_fk()
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("device.id", ondelete="SET NULL"), nullable=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_conversation.id", ondelete="CASCADE"), nullable=True, index=True
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_contact.id", ondelete="SET NULL"), nullable=True
    )
    # One run per inbound message: the idempotency anchor for redelivered/retried jobs.
    trigger_message_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("message.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    reply_message_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("message.id", ondelete="SET NULL"), nullable=True
    )
    # AI employee: the OpenMaytapi user the agent acted for (NULL for the customer-facing agent).
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("user.id", ondelete="SET NULL"), nullable=True, index=True
    )
    employee_conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("employee_conversation.id", ondelete="SET NULL"), nullable=True
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="whatsapp")
    # The final reply text, persisted before delivery so a retried job re-sends it instead of re-running the LLM.
    reply_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[AgentRunStatus] = mapped_column(String(24), nullable=False, default=AgentRunStatus.RUNNING)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    steps_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tool_calls_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False, default=0)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()"), index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentStep(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Safe execution metadata ("Used knowledge_search - Retrieved 3 passages"). Never model reasoning."""

    __tablename__ = "agent_step"
    __table_args__ = (Index("ix_agent_step_run_index", "run_id", "step_index"),)

    organization_id: Mapped[uuid.UUID] = _org_fk()
    run_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_run.id", ondelete="CASCADE"), nullable=False
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    step_type: Mapped[str] = mapped_column(String(32), nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class AgentToolCall(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agent_tool_call"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_run.id", ondelete="CASCADE"), nullable=True, index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_conversation.id", ondelete="SET NULL"), nullable=True
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_contact.id", ondelete="SET NULL"), nullable=True
    )
    # AI employee: the OpenMaytapi user the agent acted for (NULL for the customer-facing agent).
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("user.id", ondelete="SET NULL"), nullable=True, index=True
    )
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    risk_level: Mapped[ToolRisk] = mapped_column(String(24), nullable=False)
    arguments: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    args_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AgentApproval(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agent_approval"
    __table_args__ = (Index("ix_agent_approval_org_status", "organization_id", "status"),)

    organization_id: Mapped[uuid.UUID] = _org_fk()
    device_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("device.id", ondelete="SET NULL"), nullable=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_conversation.id", ondelete="SET NULL"), nullable=True
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_contact.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_run.id", ondelete="SET NULL"), nullable=True
    )
    tool_call_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_tool_call.id", ondelete="SET NULL"), nullable=True
    )
    # AI employee: the OpenMaytapi user the agent acted for (NULL for the customer-facing agent).
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("user.id", ondelete="SET NULL"), nullable=True, index=True
    )
    employee_conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("employee_conversation.id", ondelete="SET NULL"), nullable=True
    )
    requester_role: Mapped[ContactRole] = mapped_column(String(20), nullable=False, default=ContactRole.CUSTOMER)
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False)
    arguments: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    args_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    code: Mapped[str] = mapped_column(String(12), nullable=False)
    status: Mapped[ApprovalStatus] = mapped_column(String(20), nullable=False, default=ApprovalStatus.PENDING)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class AgentMemory(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Long-term semantic memory about one contact (facts, preferences, past-conversation episodes)."""

    __tablename__ = "agent_memory"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    contact_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_contact.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="fact")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM), nullable=True)
    importance: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    source_conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_conversation.id", ondelete="SET NULL"), nullable=True
    )
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KnowledgeDocument(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "knowledge_document"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    filename: Mapped[str | None] = mapped_column(String(300), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source: Mapped[str] = mapped_column(String(300), nullable=False, default="upload")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[KnowledgeDocumentStatus] = mapped_column(
        String(20), nullable=False, default=KnowledgeDocumentStatus.PROCESSING
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class KnowledgeChunk(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "knowledge_chunk"
    __table_args__ = (Index("ix_knowledge_chunk_doc_index", "document_id", "chunk_index"),)

    organization_id: Mapped[uuid.UUID] = _org_fk()
    document_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("knowledge_document.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM), nullable=True)


class AgentHttpTool(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An org-defined tool: the agent calls the org's own HTTPS endpoint (CRM, order system, ...).

    Requests are HMAC-signed with ``secret`` exactly like outbound webhooks, so the org can verify them.
    """

    __tablename__ = "agent_http_tool"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_agent_http_tool_org_name"),)

    organization_id: Mapped[uuid.UUID] = _org_fk()
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    input_schema: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    url: Mapped[str] = mapped_column(String(2000), nullable=False)
    secret: Mapped[str] = mapped_column(String(128), nullable=False)
    risk_level: Mapped[ToolRisk] = mapped_column(String(24), nullable=False, default=ToolRisk.READ_ONLY)
    allowed_roles: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=lambda: [ContactRole.CUSTOMER.value, ContactRole.OPERATOR.value]
    )
    timeout_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
