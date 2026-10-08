"""Message send/read schemas — one model per endpoint in the public message API."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import ORMModel


class MediaInput(BaseModel):
    """A media source: exactly one of ``url``, ``base64``, or ``media_id``."""

    url: str | None = None
    base64: str | None = None
    media_id: uuid.UUID | None = None
    mime: str | None = None
    filename: str | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> MediaInput:
        provided = [x for x in (self.url, self.base64, self.media_id) if x]
        if len(provided) != 1:
            raise ValueError("provide exactly one of: url, base64, media_id")
        return self


class _SendBase(BaseModel):
    device_id: uuid.UUID
    to: str = Field(min_length=1, description="E.164 (no +) or a WhatsApp JID")
    reply_to: str | None = None
    mentions: list[str] | None = None


class SendMessageRequest(_SendBase):
    text: str = Field(min_length=1, max_length=65536)


class SendImageRequest(_SendBase):
    media: MediaInput
    caption: str | None = Field(default=None, max_length=4096)


class SendVideoRequest(_SendBase):
    media: MediaInput
    caption: str | None = Field(default=None, max_length=4096)
    gif_playback: bool = False


class SendAudioRequest(_SendBase):
    media: MediaInput
    voice: bool = Field(default=False, description="Send as a push-to-talk voice note")


class SendDocumentRequest(_SendBase):
    media: MediaInput
    filename: str | None = Field(default=None, max_length=255)
    caption: str | None = Field(default=None, max_length=4096)


class SendStickerRequest(_SendBase):
    media: MediaInput


class SendLocationRequest(_SendBase):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    name: str | None = None
    address: str | None = None


class ContactCard(BaseModel):
    full_name: str
    phone: str
    organization: str | None = None


class SendContactRequest(_SendBase):
    contacts: list[ContactCard] = Field(min_length=1)


class SendPollRequest(_SendBase):
    question: str = Field(min_length=1, max_length=255)
    options: list[str] = Field(min_length=2, max_length=12)
    selectable_count: int = Field(default=1, ge=1)


class SendReactionRequest(BaseModel):
    device_id: uuid.UUID
    to: str
    message_id: str = Field(description="wa_message_id to react to")
    emoji: str = Field(default="", description='Emoji, or "" to remove the reaction')


class SendTypingRequest(BaseModel):
    device_id: uuid.UUID
    to: str
    state: str = Field(default="typing", pattern="^(typing|paused|recording)$")


class MarkReadRequest(BaseModel):
    device_id: uuid.UUID
    message_id: uuid.UUID | None = None
    chat_jid: str | None = None

    @model_validator(mode="after")
    def _one_target(self) -> MarkReadRequest:
        if not self.message_id and not self.chat_jid:
            raise ValueError("provide message_id or chat_jid")
        return self


class MessageAccepted(BaseModel):
    message_id: uuid.UUID
    wa_message_id: str | None = None
    status: str
    to: str


class MediaPublic(ORMModel):
    id: uuid.UUID
    message_id: uuid.UUID | None = None
    mime_type: str
    size_bytes: int
    filename: str | None = None
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    status: str
    created_at: datetime | None = None


class MessagePublic(ORMModel):
    id: uuid.UUID
    device_id: uuid.UUID
    wa_message_id: str | None = None
    direction: str
    type: str
    chat_jid: str | None = None
    from_jid: str | None = None
    to_jid: str | None = None
    payload: dict = {}
    status: str
    error: str | None = None
    timestamp: datetime | None = None
    created_at: datetime
    media: list[MediaPublic] = []


# --- Group creation ------------------------------------------------------------------------------
class GroupMember(BaseModel):
    phone: str
    first_name: str | None = None
    last_name: str | None = None


class GroupCreateRequest(BaseModel):
    device_id: uuid.UUID
    name: str = Field(min_length=1, max_length=100)
    members: list[GroupMember] = Field(min_length=1, max_length=256)
    message: str | None = Field(default=None, max_length=4096)
    # Each member is added after a random wait in [min, max] seconds — an organic cadence, not a fixed gap.
    min_delay_seconds: int = Field(default=3, ge=0, le=120)
    max_delay_seconds: int = Field(default=10, ge=0, le=300)

    @model_validator(mode="after")
    def _check_delay_range(self) -> GroupCreateRequest:
        if self.max_delay_seconds < self.min_delay_seconds:
            raise ValueError("max_delay_seconds must be >= min_delay_seconds")
        return self


class GroupCreatedResponse(BaseModel):
    id: str
    subject: str
    total: int
    added_now: int
    pending: int
    invalid: list[str] = []
