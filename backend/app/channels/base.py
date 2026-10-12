"""Channel-independent messaging contract for the AI employee.

Channel adapters (WhatsApp Cloud API today; Slack/Telegram/Discord/Web later) translate their wire formats into
``InboundMessage`` and send ``OutboundMessage``. Nothing channel-specific (Meta JSON, Graph API details,
webhook internals) crosses into the agent core, which only understands ``AgentMessage``.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field


class ChannelSendError(Exception):
    """A send failed. ``retryable`` marks transport errors, 429, 5xx and throttling codes."""

    def __init__(self, message: str, *, retryable: bool, code: int | None = None) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.code = code


class Attachment(BaseModel):
    kind: str  # image | document | audio | video | sticker | location | contacts | unsupported
    media_ref: str | None = None  # opaque channel reference, resolved only through the adapter
    mime_type: str | None = None
    filename: str | None = None
    caption: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class InboundMessage(BaseModel):
    """What an adapter produces from a webhook: an authenticated sender and content."""

    channel: str
    external_message_id: str
    sender_external_id: str
    sender_name: str | None = None
    sender_phone: str | None = None  # digits of the sender's real number, when the channel knows it
    text: str = ""
    attachments: list[Attachment] = Field(default_factory=list)
    timestamp: datetime
    button_id: str | None = None  # interactive reply payload (e.g. approval decisions)
    reply_to_external_id: str | None = None
    is_supported: bool = True
    unsupported_reason: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class DeliveryUpdate(BaseModel):
    channel: str
    external_message_id: str
    status: str  # sent | delivered | read | failed
    timestamp: datetime
    error: str | None = None


class ParsedWebhook(BaseModel):
    messages: list[InboundMessage] = Field(default_factory=list)
    deliveries: list[DeliveryUpdate] = Field(default_factory=list)


class AgentMessage(BaseModel):
    """The only message type the AI employee core understands."""

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    user_id: uuid.UUID
    organization_id: uuid.UUID
    conversation_id: uuid.UUID
    channel: str
    external_message_id: str | None = None
    role: str = "user"
    content: str = ""
    attachments: list[Attachment] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Button(BaseModel):
    id: str = Field(..., max_length=256)
    title: str = Field(..., max_length=20)


class ChannelAdapter(ABC):
    channel: str
    max_text_length: int = 4000

    @abstractmethod
    def verify_subscription(self, params: Mapping[str, str]) -> str | None:
        """Webhook handshake. Return the challenge to echo, or None."""

    @abstractmethod
    def verify_signature(self, headers: Mapping[str, str], raw_body: bytes) -> bool:
        """Authenticate that the webhook body came from the provider."""

    @abstractmethod
    def parse_event(self, payload: dict[str, Any]) -> ParsedWebhook:
        """Normalize a provider payload. Must never raise."""

    @abstractmethod
    async def send_text(self, to: str, text: str) -> list[str]:
        """Send text (split if needed); returns provider message ids."""

    @abstractmethod
    async def send_buttons(self, to: str, text: str, buttons: list[Button]) -> list[str]:
        """Send a message with quick-reply buttons (falls back to text on channels without them)."""

    @abstractmethod
    async def mark_as_read(self, external_message_id: str, *, typing: bool = False) -> None: ...

    def split_text(self, text: str) -> list[str]:
        limit = self.max_text_length
        text = text.strip()
        if len(text) <= limit:
            return [text] if text else []
        parts: list[str] = []
        while len(text) > limit:
            window = text[:limit]
            cut = max(window.rfind("\n\n"), window.rfind("\n"), window.rfind(". "), window.rfind(" "))
            if cut < limit // 2:
                cut = limit
            parts.append(text[:cut].rstrip())
            text = text[cut:].lstrip()
        if text:
            parts.append(text)
        return parts
