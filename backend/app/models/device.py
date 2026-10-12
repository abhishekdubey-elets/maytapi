"""Device and Session (encrypted WhatsApp auth state) models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, LargeBinary, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.domain.enums import DeviceStatus, SessionState

if TYPE_CHECKING:
    from app.models.organization import Organization


class Device(Base, UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "device"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    phone_number: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    wa_jid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[DeviceStatus] = mapped_column(
        String(20), nullable=False, default=DeviceStatus.INITIALIZING, index=True
    )
    bridge_node: Mapped[str | None] = mapped_column(String(120), nullable=True)
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    organization: Mapped[Organization] = relationship()
    # selectin so ``device.session`` is safe to touch after a plain ``session.get`` in async code paths
    # (event ingest, logout, force-logout) without triggering a lazy load outside the greenlet.
    session: Mapped[Session | None] = relationship(
        back_populates="device", uselist=False, cascade="all, delete-orphan", lazy="selectin"
    )

    @property
    def is_connected(self) -> bool:
        return self.status == DeviceStatus.CONNECTED


class Session(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "session"

    device_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("device.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    creds_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    dek_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state: Mapped[SessionState] = mapped_column(String(20), nullable=False, default=SessionState.PENDING)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    device: Mapped[Device] = relationship(back_populates="session")


class DeviceContact(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A WhatsApp contact as the linked phone knows it: the name saved in the phone's address book ("Brother") and
    the person's own profile name. Only kept for devices that mirror their WhatsApp."""

    __tablename__ = "device_contact"
    __table_args__ = (UniqueConstraint("device_id", "jid", name="uq_device_contact_jid"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("organization.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("device.id", ondelete="CASCADE"), nullable=False
    )
    jid: Mapped[str] = mapped_column(String(64), nullable=False)
    lid: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    saved_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    push_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
