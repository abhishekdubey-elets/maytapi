"""Typed models for the bridge protocol (see docs/BRIDGE_PROTOCOL.md)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.domain.enums import MessageType


class MediaRef(BaseModel):
    url: str | None = None
    mime: str | None = None
    filename: str | None = None


class LocationPayload(BaseModel):
    latitude: float
    longitude: float
    name: str | None = None
    address: str | None = None


class PollPayload(BaseModel):
    question: str
    options: list[str]
    selectable_count: int = 1


class ReactionPayload(BaseModel):
    message_id: str
    emoji: str


class SendCommand(BaseModel):
    """A normalized send instruction handed to the bridge."""

    client_ref: str
    type: MessageType
    to: str
    text: str | None = None
    media: MediaRef | None = None
    location: LocationPayload | None = None
    poll: PollPayload | None = None
    reaction: ReactionPayload | None = None
    contacts: list[dict[str, Any]] | None = None
    reply_to: str | None = None
    mentions: list[str] | None = None


class SendResult(BaseModel):
    wa_message_id: str | None = None
    status: str = "sent"


class BridgeSessionStatus(BaseModel):
    status: str
    phone: str | None = None
    wa_jid: str | None = None
    battery: int | None = None
    last_seen_at: str | None = None
    qr: str | None = None


class BridgeEvent(BaseModel):
    """Envelope of an event emitted by the bridge back to the control plane."""

    id: str
    type: Literal[
        "qr.updated",
        "connection.update",
        "message.received",
        "message.status",
        "message.sent_from_phone",
        "history.sync",
        "contacts.sync",
        "presence.update",
        "group.update",
        "session.expired",
    ]
    device_id: str
    org_id: str | None = None
    ts: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
