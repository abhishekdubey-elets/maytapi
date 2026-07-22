"""Message and Media models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.domain.enums import MediaStatus, MessageDirection, MessageStatus, MessageType

if TYPE_CHECKING:
    pass


class Message(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "message"
    __table_args__ = (
        UniqueConstraint("organization_id", "client_ref", name="uq_message_client_ref"),
        Index("ix_message_org_created", "organization_id", "created_at"),
        Index("ix_message_device_ts", "device_id", "timestamp"),
        Index("ix_message_chat", "device_id", "chat_jid"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"), nullable=False
    )
    device_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("device.id", ondelete="CASCADE"), nullable=False
    )
    wa_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    client_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    direction: Mapped[MessageDirection] = mapped_column(String(10), nullable=False)
    type: Mapped[MessageType] = mapped_column(String(20), nullable=False)
    chat_jid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    from_jid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_jid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[MessageStatus] = mapped_column(String(20), nullable=False, default=MessageStatus.QUEUED)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    media: Mapped[list[Media]] = relationship(
        back_populates="message", cascade="all, delete-orphan", lazy="selectin"
    )


class Media(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "media"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"), nullable=False, index=True
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("message.id", ondelete="CASCADE"), nullable=True, index=True
    )
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(160), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[MediaStatus] = mapped_column(String(20), nullable=False, default=MediaStatus.PENDING)

    message: Mapped[Message | None] = relationship(back_populates="media")
