"""AI employee models: org settings, WhatsApp identity links, link codes, inbound events, conversations.

The AI employee is the org *staff's* interface to OpenMaytapi over the official WhatsApp Cloud API. A WhatsApp
number is only ever resolved to an existing ``user`` through an explicit, user-initiated link
(``employee_identity``); the agent then acts with that user's membership permissions in ``organization_id``.
Agent runs, steps, tool calls and approvals reuse the shared ``agent_*`` tables (``actor_user_id`` set).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.domain.enums import AgentConversationStatus, EmployeeEventStatus, EmployeeIdentityStatus


def _org_fk() -> Mapped[uuid.UUID]:
    return mapped_column(PgUUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"), nullable=False)


def _user_fk(*, index: bool = True) -> Mapped[uuid.UUID]:
    return mapped_column(PgUUID(as_uuid=True), ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=index)


class EmployeeSettings(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Per-org admin controls for the AI employee."""

    __tablename__ = "employee_settings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    allowed_tools: Mapped[list | None] = mapped_column(JSONB, nullable=True)  # None = every whitelisted tool
    llm_provider: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    daily_token_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # "standard": approve high-risk + critical.  "strict": approve every write (low-risk too).
    approval_policy: Mapped[str] = mapped_column(String(20), nullable=False, default="standard")
    memory_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Optional QR-linked (Baileys bridge) device that acts as the AI employee's number - an alternative to the
    # Meta Cloud API. Messages to this device go to the AI employee, never to the customer-facing agent.
    bridge_device_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("device.id", ondelete="SET NULL"), nullable=True, unique=True
    )


class EmployeeIdentity(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A WhatsApp number linked by its owner to (user, organization)."""

    __tablename__ = "employee_identity"
    __table_args__ = (UniqueConstraint("channel", "external_id", name="uq_employee_identity_channel_external"),)

    organization_id: Mapped[uuid.UUID] = _org_fk()
    user_id: Mapped[uuid.UUID] = _user_fk()
    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="whatsapp")
    # Cloud API: wa_id (E.164 digits). QR-linked device: "<device_id>:<sender jid>" (scoped to that device).
    external_id: Mapped[str] = mapped_column(String(160), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[EmployeeIdentityStatus] = mapped_column(
        String(20), nullable=False, default=EmployeeIdentityStatus.ACTIVE
    )
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmployeeLinkCode(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One-time code a logged-in user generates in the dashboard and sends from WhatsApp to prove ownership."""

    __tablename__ = "employee_link_code"

    organization_id: Mapped[uuid.UUID] = _org_fk()
    user_id: Mapped[uuid.UUID] = _user_fk()
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)  # sha256; raw code never stored
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_by_external_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    # Invite bound to one WhatsApp number (digits): only that number can redeem it.
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )


class EmployeeInboundEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Every accepted Cloud API message is persisted before queuing: the idempotency anchor."""

    __tablename__ = "employee_inbound_event"
    __table_args__ = (UniqueConstraint("channel", "external_id", name="uq_employee_inbound_channel_external"),)

    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="whatsapp")
    external_id: Mapped[str] = mapped_column(String(160), nullable=False)
    sender_external_id: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)  # normalized InboundMessage, never the raw webhook
    status: Mapped[EmployeeEventStatus] = mapped_column(
        String(20), nullable=False, default=EmployeeEventStatus.QUEUED, index=True
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmployeeConversation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "employee_conversation"
    __table_args__ = (Index("ix_employee_conversation_user_status", "user_id", "status"),)

    organization_id: Mapped[uuid.UUID] = _org_fk()
    user_id: Mapped[uuid.UUID] = _user_fk(index=False)
    identity_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("employee_identity.id", ondelete="SET NULL"), nullable=True
    )
    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="whatsapp")
    status: Mapped[AgentConversationStatus] = mapped_column(
        String(20), nullable=False, default=AgentConversationStatus.ACTIVE
    )
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmployeeMessage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Transcript of the staff <-> AI employee chat (separate from tenant devices' ``message`` table)."""

    __tablename__ = "employee_message"
    __table_args__ = (
        UniqueConstraint("channel", "external_message_id", name="uq_employee_message_channel_external"),
        Index("ix_employee_message_conversation_created", "conversation_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = _org_fk()
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("employee_conversation.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = _user_fk(index=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="whatsapp")
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # user | assistant
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    attachments: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    external_message_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    delivery_status: Mapped[str] = mapped_column(String(20), nullable=False, default="received")
    delivery_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("agent_run.id", ondelete="SET NULL"), nullable=True
    )
