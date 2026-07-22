"""Message API routes — the core product surface (accepts API key or dashboard JWT).

Every ``send*`` endpoint honors an ``Idempotency-Key`` header: a repeated key returns the original result
instead of sending twice.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Header, Query, status

from app.api.deps import OrgContext, get_uow, require_any
from app.db.uow import UnitOfWork
from app.domain.enums import MessageDirection, MessageStatus, MessageType
from app.domain.permissions import Permission
from app.schemas.common import Message as Ack
from app.schemas.common import Page
from app.schemas.message import (
    GroupCreatedResponse,
    GroupCreateRequest,
    MarkReadRequest,
    MessageAccepted,
    MessagePublic,
    SendAudioRequest,
    SendContactRequest,
    SendDocumentRequest,
    SendImageRequest,
    SendLocationRequest,
    SendMessageRequest,
    SendPollRequest,
    SendReactionRequest,
    SendStickerRequest,
    SendTypingRequest,
    SendVideoRequest,
)
from app.services.message_service import MessageService

router = APIRouter(prefix="/messages", tags=["messages"])

_SEND = require_any(Permission.MESSAGES_SEND)
_READ = require_any(Permission.MESSAGES_READ)


def _idem(idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> str | None:
    return idempotency_key


@router.post("/sendMessage", response_model=MessageAccepted, status_code=status.HTTP_202_ACCEPTED)
async def send_message(
    body: SendMessageRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
    client_ref: str | None = Depends(_idem),
) -> MessageAccepted:
    return await MessageService(uow).send_text(ctx.org_id, body, client_ref=client_ref)


@router.post("/sendImage", response_model=MessageAccepted, status_code=status.HTTP_202_ACCEPTED)
async def send_image(
    body: SendImageRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
    client_ref: str | None = Depends(_idem),
) -> MessageAccepted:
    return await MessageService(uow).send_image(ctx.org_id, body, client_ref=client_ref)


@router.post("/sendVideo", response_model=MessageAccepted, status_code=status.HTTP_202_ACCEPTED)
async def send_video(
    body: SendVideoRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
    client_ref: str | None = Depends(_idem),
) -> MessageAccepted:
    return await MessageService(uow).send_video(ctx.org_id, body, client_ref=client_ref)


@router.post("/sendAudio", response_model=MessageAccepted, status_code=status.HTTP_202_ACCEPTED)
async def send_audio(
    body: SendAudioRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
    client_ref: str | None = Depends(_idem),
) -> MessageAccepted:
    return await MessageService(uow).send_audio(ctx.org_id, body, client_ref=client_ref)


@router.post("/sendDocument", response_model=MessageAccepted, status_code=status.HTTP_202_ACCEPTED)
async def send_document(
    body: SendDocumentRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
    client_ref: str | None = Depends(_idem),
) -> MessageAccepted:
    return await MessageService(uow).send_document(ctx.org_id, body, client_ref=client_ref)


@router.post("/sendSticker", response_model=MessageAccepted, status_code=status.HTTP_202_ACCEPTED)
async def send_sticker(
    body: SendStickerRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
    client_ref: str | None = Depends(_idem),
) -> MessageAccepted:
    return await MessageService(uow).send_sticker(ctx.org_id, body, client_ref=client_ref)


@router.post("/sendLocation", response_model=MessageAccepted, status_code=status.HTTP_202_ACCEPTED)
async def send_location(
    body: SendLocationRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
    client_ref: str | None = Depends(_idem),
) -> MessageAccepted:
    return await MessageService(uow).send_location(ctx.org_id, body, client_ref=client_ref)


@router.post("/sendContact", response_model=MessageAccepted, status_code=status.HTTP_202_ACCEPTED)
async def send_contact(
    body: SendContactRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
    client_ref: str | None = Depends(_idem),
) -> MessageAccepted:
    return await MessageService(uow).send_contact(ctx.org_id, body, client_ref=client_ref)


@router.post("/sendPoll", response_model=MessageAccepted, status_code=status.HTTP_202_ACCEPTED)
async def send_poll(
    body: SendPollRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
    client_ref: str | None = Depends(_idem),
) -> MessageAccepted:
    return await MessageService(uow).send_poll(ctx.org_id, body, client_ref=client_ref)


@router.post("/sendReaction", response_model=MessageAccepted, status_code=status.HTTP_202_ACCEPTED)
async def send_reaction(
    body: SendReactionRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
    client_ref: str | None = Depends(_idem),
) -> MessageAccepted:
    return await MessageService(uow).send_reaction(ctx.org_id, body, client_ref=client_ref)


@router.post("/sendTyping", response_model=Ack)
async def send_typing(
    body: SendTypingRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
) -> Ack:
    await MessageService(uow).send_typing(ctx.org_id, body.device_id, body.to, body.state)
    return Ack(message="Presence updated")


@router.post("/markRead", response_model=Ack)
async def mark_read(
    body: MarkReadRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
) -> Ack:
    await MessageService(uow).mark_read(ctx.org_id, body.device_id, message_id=body.message_id, chat_jid=body.chat_jid)
    return Ack(message="Marked read")


@router.get("", response_model=Page[MessagePublic])
async def list_messages(
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
    device_id: uuid.UUID | None = None,
    chat_jid: str | None = None,
    direction: MessageDirection | None = None,
    type: MessageType | None = None,
    status_: MessageStatus | None = Query(default=None, alias="status"),
    since: datetime | None = None,
    until: datetime | None = None,
    q: str | None = None,
) -> Page[MessagePublic]:
    result = await MessageService(uow).list_messages(
        ctx.org_id,
        limit=limit,
        cursor=cursor,
        device_id=device_id,
        chat_jid=chat_jid,
        direction=direction,
        type_=type,
        status=status_,
        since=since,
        until=until,
        search=q,
    )
    return Page(
        data=[MessagePublic.model_validate(m) for m in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )


@router.get("/conversations", response_model=list[MessagePublic])
async def list_conversations(
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
    device_id: uuid.UUID | None = None,
) -> list[MessagePublic]:
    """Latest message per chat — the conversation list for the inbox UI."""
    convos = await MessageService(uow).list_conversations(ctx.org_id, device_id=device_id)
    return [MessagePublic.model_validate(m) for m in convos]


@router.get("/groups")
async def list_groups(
    device_id: uuid.UUID,
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
) -> list[dict]:
    """WhatsApp groups the device participates in (id, subject, size)."""
    return await MessageService(uow).list_groups(ctx.org_id, device_id)


@router.post("/groups", response_model=GroupCreatedResponse, status_code=status.HTTP_201_CREATED)
async def create_group(
    body: GroupCreateRequest,
    ctx: OrgContext = Depends(_SEND),
    uow: UnitOfWork = Depends(get_uow),
) -> GroupCreatedResponse:
    """Create a WhatsApp group, add members (paced by the per-member delay), and post the welcome message."""
    return await MessageService(uow).create_group(ctx.org_id, body)


@router.get("/{message_id}", response_model=MessagePublic)
async def get_message(
    message_id: uuid.UUID,
    ctx: OrgContext = Depends(_READ),
    uow: UnitOfWork = Depends(get_uow),
) -> MessagePublic:
    msg = await MessageService(uow).get_message(ctx.org_id, message_id)
    return MessagePublic.model_validate(msg)


@router.delete("/{message_id}", response_model=Ack)
async def delete_message(
    message_id: uuid.UUID,
    ctx: OrgContext = Depends(require_any(Permission.MESSAGES_DELETE)),
    uow: UnitOfWork = Depends(get_uow),
    for_everyone: bool = False,
) -> Ack:
    await MessageService(uow).delete_message(ctx.org_id, message_id, for_everyone=for_everyone)
    return Ack(message="Message deleted")
