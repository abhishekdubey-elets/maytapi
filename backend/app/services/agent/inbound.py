"""Inbound pipeline: a platform message a device received -> (maybe) an agent reply on the same chat.

    event ingest (bridge) --commit--> enqueue agent.handle_inbound(message_id)
    worker: filters -> contact -> pause/takeover/rate-limit -> conversation -> read+typing
            -> commands | media -> AgentRuntime -> persist reply_text -> MessageService.send_text

The agent never talks to WhatsApp directly: replies go through ``MessageService.send_text`` with
``client_ref=agent:<run_id>`` (idempotent), so quotas, usage metering, message logs, status tracking and
webhooks all behave exactly like any other outbound message.
"""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime, timedelta

import orjson
from sqlalchemy import select

from app.core.config import settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import (
    AgentConversationStatus,
    AgentRunStatus,
    ContactRole,
    EventType,
    MessageDirection,
    MessageType,
)
from app.infra.bridge import get_bridge_client
from app.infra.llm.base import ImageInput
from app.infra.llm.factory import get_llm
from app.infra.redis import get_redis, publish, rate_limit
from app.infra.storage import get_storage
from app.models.agent import AgentConfig, AgentContact, AgentConversation, AgentRun
from app.models.device import Device
from app.models.message import Message
from app.schemas.message import SendMessageRequest
from app.services.agent import jobs
from app.services.agent.approvals import requester_notice
from app.services.agent.commands import CommandHandler, looks_like_command
from app.services.agent.context import AgentTurn
from app.services.agent.documents import SUPPORTED_TYPES, ExtractionError, extract_text
from app.services.agent.memory import message_text
from app.services.agent.runtime import AgentRuntime
from app.services.agent.tools.registry import build_toolset
from app.services.agent.util import mask_jid

logger = get_logger("agent.inbound")

AGENT_REF_PREFIX = "agent:"
_MAX_MEDIA_BYTES = 5_000_000
_VISION_MIME = {"image/jpeg", "image/png", "image/webp", "image/gif"}
_ANSWERABLE = {MessageType.TEXT, MessageType.IMAGE, MessageType.DOCUMENT}
WS_ORG_CHANNEL = "om:ws:org:{org_id}"


def _user_part(jid: str | None) -> str:
    return (jid or "").split("@", 1)[0].split(":", 1)[0].lstrip("+")


def _jid_in(jid: str | None, entries: list[str] | None) -> bool:
    """Match a JID against config entries given as bare numbers or full JIDs."""
    if not jid or not entries:
        return False
    user = _user_part(jid)
    return any(e == jid or _user_part(e) == user for e in entries)


def _is_ignorable_chat(chat_jid: str) -> bool:
    return chat_jid.endswith(("@broadcast", "@newsletter")) or chat_jid.startswith("status@")


async def agent_should_handle(uow: UnitOfWork, device: Device, message: Message) -> bool:
    """Cheap pre-check done inside event ingest before enqueuing (1-2 indexed queries)."""
    if message.direction != MessageDirection.INBOUND or not message.chat_jid or _is_ignorable_chat(message.chat_jid):
        return False
    from app.channels.bridge_device import is_employee_device

    if await is_employee_device(uow, device):
        return False  # this device is the AI employee's number - staff chats never reach the customer agent
    config = await uow.agent_configs.resolve(device.organization_id, device.id)
    return bool(config and config.enabled)


class AgentInboundService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow
        self.bridge = get_bridge_client()

    async def handle(self, message_id: uuid.UUID) -> str:
        message = await self.uow.messages.get(message_id)
        if message is None or message.direction != MessageDirection.INBOUND or not message.chat_jid:
            return "skipped:not_inbound"
        prior = await self.uow.agent_runs.get_by_trigger(message.id)
        if prior is not None:
            return await self._replay(prior, message)

        lock_key = f"agent:lock:msg:{message.id}"
        redis = get_redis()
        if not await redis.set(lock_key, "1", nx=True, ex=300):
            return "skipped:in_progress"
        try:
            return await self._handle(message)
        finally:
            await redis.delete(lock_key)

    # ------------------------------------------------------------------ main path
    async def _handle(self, message: Message) -> str:
        device = await self.uow.devices.get(message.device_id)
        if device is None:
            return "skipped:no_device"
        org_id = device.organization_id
        config = await self.uow.agent_configs.resolve(org_id, device.id)
        if config is None or not config.enabled:
            return "skipped:disabled"
        chat_jid = message.chat_jid or ""
        if _is_ignorable_chat(chat_jid):
            return "skipped:broadcast"
        is_group = chat_jid.endswith("@g.us")
        if is_group and not config.reply_in_groups:
            return "skipped:group"
        sender_jid = (message.payload or {}).get("participant") or message.from_jid or chat_jid
        if _jid_in(sender_jid, config.blocked_jids) or (
            config.allowed_jids and not _jid_in(sender_jid, config.allowed_jids)
        ):
            return "skipped:not_allowed"
        role = ContactRole.OPERATOR if _jid_in(sender_jid, config.operator_jids) else ContactRole.CUSTOMER

        now = datetime.now(UTC)
        contact = await self._contact(device, chat_jid, (message.payload or {}).get("push_name"), now)
        if contact.is_blocked:
            return "skipped:blocked"
        if contact.paused_until and contact.paused_until > now:
            return "skipped:paused"
        if await self._human_recently_replied(device, chat_jid, now):
            return "skipped:human_takeover"
        try:
            allowed, _, _ = await rate_limit(f"agent:contact:{contact.id}", settings.agent_contact_rate_limit_per_min)
        except Exception:  # fail open when Redis is unavailable
            allowed = True
        if not allowed:
            logger.info("agent_rate_limited", contact=mask_jid(contact.jid))
            return "skipped:rate_limited"

        conversation = await self._conversation(device, contact, chat_jid, now, started_at=message.created_at or now)
        conversation.message_count += 1
        conversation.last_message_at = now
        if not conversation.title and message_text(message).strip():
            conversation.title = message_text(message).strip().splitlines()[0][:60]
        await self.uow.commit()  # checkpoint: contact + conversation durable before slow work

        await self._read_and_type(device, message)

        if message.type not in _ANSWERABLE:
            if message.type == MessageType.AUDIO:
                await self._send(
                    device,
                    conversation,
                    None,
                    "Sorry, I can't listen to voice notes yet - could you type your message?",
                )
            return f"skipped:{message.type}"

        text = message_text(message)
        if message.type == MessageType.TEXT and looks_like_command(text):
            outcome = await CommandHandler(self.uow).handle(text, contact=contact, role=role, conversation=conversation)
            if outcome is not None:
                if outcome.reset:
                    self._close(conversation)
                    jobs.enqueue("summarize_conversation", conversation_id=str(conversation.id), final=True)
                await self.uow.commit()
                await self._send(device, conversation, None, outcome.text)
                if outcome.decision is not None:
                    await self.notify_requester(outcome.decision.approval, requester_notice(outcome.decision))
                return "command"

        images, attachments = await self._resolve_media(message)
        turn = AgentTurn(
            org_id=org_id,
            text=text if message.type == MessageType.TEXT else (message.payload or {}).get("caption", ""),
            role=role,
            device_id=device.id,
            contact=contact,
            conversation=conversation,
            trigger_message_id=message.id,
            images=images,
            attachment_texts=attachments,
            source="whatsapp",
        )
        result = await self.run_turn(turn, config)
        await self._send(device, conversation, result.run, result.text)
        if conversation.message_count >= settings.agent_summary_trigger_messages:
            jobs.enqueue("summarize_conversation", conversation_id=str(conversation.id), final=False)
        return str(result.status)

    async def run_turn(self, turn: AgentTurn, config: AgentConfig | None):  # type: ignore[no-untyped-def]
        org = await self.uow.organizations.get(turn.org_id)
        toolset = await build_toolset(self.uow, turn.org_id, config)
        llm = get_llm(config.llm_provider if config else None, config.model if config else None)
        runtime = AgentRuntime(self.uow, llm, toolset, config, business=org.name if org else "the business")
        result = await runtime.run(turn)
        result.run.reply_text = result.text
        await self.uow.commit()
        return result

    # ------------------------------------------------------------------ delivery
    async def _send(self, device: Device, conversation: AgentConversation, run: AgentRun | None, text: str) -> None:
        from app.services.message_service import MessageService
        from app.services.webhook_service import WebhookService

        ref = f"{AGENT_REF_PREFIX}{run.id}" if run is not None else f"{AGENT_REF_PREFIX}cmd:{uuid.uuid4()}"
        try:
            accepted = await MessageService(self.uow).send_text(
                device.organization_id,
                SendMessageRequest(device_id=device.id, to=conversation.chat_jid, text=text),
                client_ref=ref,
            )
        except AppError as exc:  # device disconnected, bridge down, quota exhausted ...
            logger.warning("agent_reply_not_delivered", code=exc.code, conversation_id=str(conversation.id))
            if run is not None:
                run.error = f"reply_not_delivered: {exc.code}"
                await self.uow.commit()
            return
        conversation.message_count += 1
        conversation.last_message_at = datetime.now(UTC)
        if run is not None:
            run.reply_message_id = accepted.message_id
            await WebhookService(self.uow).record_event(
                organization_id=device.organization_id,
                event_type=EventType.AGENT_REPLY_SENT,
                device_id=device.id,
                data={
                    "run_id": str(run.id),
                    "message_id": str(accepted.message_id),
                    "chat_jid": conversation.chat_jid,
                    "status": str(run.status),
                    "conversation_id": str(conversation.id),
                },
            )
        await self.uow.commit()
        try:
            await publish(
                WS_ORG_CHANNEL.format(org_id=device.organization_id),
                orjson.dumps(
                    {
                        "type": "agent.reply_sent",
                        "device_id": str(device.id),
                        "data": {"conversation_id": str(conversation.id), "run_id": str(run.id) if run else None},
                    }
                ).decode(),
            )
        except Exception as exc:  # realtime push is best effort; the dashboard also polls
            logger.debug("agent_realtime_publish_failed", error=str(exc))

    async def _replay(self, run: AgentRun, message: Message) -> str:
        """A redelivered/retried job: never re-run the model; only finish delivery if it didn't happen."""
        if run.reply_message_id is not None or not run.reply_text or run.status == AgentRunStatus.RUNNING:
            return "skipped:already_handled"
        device = await self.uow.devices.get(message.device_id)
        conversation = await self.uow.agent_conversations.get(run.conversation_id) if run.conversation_id else None
        if device is None or conversation is None:
            return "skipped:already_handled"
        await self._send(device, conversation, run, run.reply_text)
        return "replayed"

    async def notify_requester(self, approval: object, text: str | None) -> None:
        """Tell the customer who triggered an approval how it was decided (dashboard or operator)."""
        from app.models.agent import AgentApproval

        assert isinstance(approval, AgentApproval)
        if not text or approval.conversation_id is None or approval.device_id is None:
            return
        conversation = await self.uow.agent_conversations.get(approval.conversation_id)
        device = await self.uow.devices.get(approval.device_id)
        if conversation is not None and device is not None:
            await self._send(device, conversation, None, text)

    # ------------------------------------------------------------------ helpers
    async def _contact(self, device: Device, chat_jid: str, push_name: str | None, now: datetime) -> AgentContact:
        contact = await self.uow.agent_contacts.get_by_jid(device.id, chat_jid)
        if contact is None:
            contact = AgentContact(
                organization_id=device.organization_id, device_id=device.id, jid=chat_jid, display_name=push_name
            )
            self.uow.agent_contacts.add(contact)
            await self.uow.flush()
        elif push_name and not chat_jid.endswith("@g.us"):
            contact.display_name = push_name
        contact.last_seen_at = now
        return contact

    async def _conversation(
        self, device: Device, contact: AgentContact, chat_jid: str, now: datetime, *, started_at: datetime
    ) -> AgentConversation:
        conversation = await self.uow.agent_conversations.active_for_contact(contact.id)
        idle_limit = timedelta(hours=settings.agent_conversation_inactivity_hours)
        if conversation and conversation.last_message_at and now - conversation.last_message_at > idle_limit:
            self._close(conversation)
            jobs.enqueue("summarize_conversation", conversation_id=str(conversation.id), final=True)
            conversation = None
        if conversation is None:
            # Starts at the triggering message so the transcript (messages since created_at) includes it.
            conversation = AgentConversation(
                organization_id=device.organization_id,
                device_id=device.id,
                contact_id=contact.id,
                chat_jid=chat_jid,
                created_at=started_at,
            )
            self.uow.agent_conversations.add(conversation)
            await self.uow.flush()
        return conversation

    @staticmethod
    def _close(conversation: AgentConversation) -> None:
        conversation.status = AgentConversationStatus.ARCHIVED
        conversation.closed_at = datetime.now(UTC)

    async def _human_recently_replied(self, device: Device, chat_jid: str, now: datetime) -> bool:
        """A teammate sent a message in this chat through the platform recently -> stay quiet (human takeover)."""
        window = now - timedelta(minutes=settings.agent_human_takeover_minutes)
        stmt = select(Message.client_ref).where(
            Message.device_id == device.id,
            Message.chat_jid == chat_jid,
            Message.direction == MessageDirection.OUTBOUND,
            Message.created_at >= window,
        )
        refs = (await self.uow.session.execute(stmt)).scalars().all()
        return any(ref is None or not ref.startswith(AGENT_REF_PREFIX) for ref in refs)

    async def _read_and_type(self, device: Device, message: Message) -> None:
        try:
            if message.wa_message_id:
                await self.bridge.mark_read(device.id, message.chat_jid or "", [message.wa_message_id])
            await self.bridge.set_presence(device.id, message.chat_jid or "", "composing")
        except Exception as exc:  # read receipts / typing are best effort
            logger.debug("agent_presence_failed", error=str(exc))

    async def _resolve_media(self, message: Message) -> tuple[list[ImageInput], list[tuple[str, str]]]:
        images: list[ImageInput] = []
        texts: list[tuple[str, str]] = []
        if message.type not in (MessageType.IMAGE, MessageType.DOCUMENT):
            return images, texts
        storage = get_storage()
        for media in message.media:
            if media.size_bytes and media.size_bytes > _MAX_MEDIA_BYTES:
                continue
            try:
                data = await storage.get(media.storage_key)
                if message.type == MessageType.IMAGE and media.mime_type in _VISION_MIME:
                    images.append(ImageInput(mime_type=media.mime_type, data_base64=base64.b64encode(data).decode()))
                elif message.type == MessageType.DOCUMENT and media.mime_type in SUPPORTED_TYPES.values():
                    texts.append((media.filename or "document", extract_text(data, media.mime_type)[:20_000]))
            except (ExtractionError, Exception) as exc:
                logger.warning("agent_media_unavailable", media_id=str(media.id), error=str(exc)[:200])
        return images, texts
