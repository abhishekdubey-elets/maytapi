"""Message service — send, list, delete, plus inbound ingest and delivery-status application.

Outbound sends are transactional in two steps: the message is persisted ``queued`` and committed *before* the
bridge call, so an idempotency replay or a bridge outage never loses the record. On success the row is
updated to ``sent`` with the WhatsApp id; on failure it is marked ``failed`` with the error.
"""

from __future__ import annotations

import base64
import binascii
import uuid
from datetime import UTC, date, datetime

from app.core.errors import DeviceNotConnectedError, QuotaExceededError, ValidationAppError
from app.core.logging import get_logger
from app.core.utils import to_whatsapp_jid as _raw_to_whatsapp_jid
from app.db.uow import UnitOfWork
from app.domain.enums import (
    DeviceStatus,
    MessageDirection,
    MessageStatus,
    MessageType,
    UsageMetric,
)
from app.infra.bridge import BridgeClient, get_bridge_client
from app.infra.bridge.schemas import (
    LocationPayload,
    MediaRef,
    PollPayload,
    ReactionPayload,
    SendCommand,
)
from app.infra.storage import Storage, get_storage
from app.infra.storage.base import build_object_key
from app.models.device import Device
from app.models.message import Media, Message
from app.schemas.message import (
    GroupCreatedResponse,
    GroupCreateRequest,
    MediaInput,
    MessageAccepted,
    SendAudioRequest,
    SendContactRequest,
    SendDocumentRequest,
    SendImageRequest,
    SendLocationRequest,
    SendMessageRequest,
    SendPollRequest,
    SendReactionRequest,
    SendStickerRequest,
    SendVideoRequest,
)

logger = get_logger("message")


def to_whatsapp_jid(to: str) -> str:
    """Resolve a recipient to a WhatsApp JID, turning an invalid number into a clean 422 (not a 500)."""
    try:
        return _raw_to_whatsapp_jid(to)
    except ValueError as exc:
        raise ValidationAppError(
            "Invalid phone number. Use full international format with country code and no '+', "
            "e.g. 919667008309 for India.",
            code="invalid_phone",
        ) from exc


class MessageService:
    def __init__(self, uow: UnitOfWork, bridge: BridgeClient | None = None, storage: Storage | None = None) -> None:
        self.uow = uow
        self.bridge = bridge or get_bridge_client()
        self.storage = storage or get_storage()

    # ================================================================== public send API
    async def send_text(self, org_id: uuid.UUID, req: SendMessageRequest, *, client_ref: str | None) -> MessageAccepted:
        device = await self._connected_device(org_id, req.device_id)
        jid = to_whatsapp_jid(req.to)
        command = SendCommand(
            client_ref="",
            type=MessageType.TEXT,
            to=jid,
            text=req.text,
            reply_to=req.reply_to,
            mentions=req.mentions,
        )
        return await self._dispatch(org_id, device, MessageType.TEXT, jid, {"text": req.text}, command, client_ref)

    async def send_image(self, org_id: uuid.UUID, req: SendImageRequest, *, client_ref: str | None) -> MessageAccepted:
        return await self._send_media(org_id, req, MessageType.IMAGE, client_ref, caption=req.caption)

    async def send_video(self, org_id: uuid.UUID, req: SendVideoRequest, *, client_ref: str | None) -> MessageAccepted:
        return await self._send_media(
            org_id, req, MessageType.VIDEO, client_ref, caption=req.caption, extra={"gif_playback": req.gif_playback}
        )

    async def send_audio(self, org_id: uuid.UUID, req: SendAudioRequest, *, client_ref: str | None) -> MessageAccepted:
        return await self._send_media(org_id, req, MessageType.AUDIO, client_ref, extra={"voice": req.voice})

    async def send_document(
        self, org_id: uuid.UUID, req: SendDocumentRequest, *, client_ref: str | None
    ) -> MessageAccepted:
        return await self._send_media(
            org_id, req, MessageType.DOCUMENT, client_ref, caption=req.caption, filename=req.filename
        )

    async def send_sticker(
        self, org_id: uuid.UUID, req: SendStickerRequest, *, client_ref: str | None
    ) -> MessageAccepted:
        return await self._send_media(org_id, req, MessageType.STICKER, client_ref)

    async def send_location(
        self, org_id: uuid.UUID, req: SendLocationRequest, *, client_ref: str | None
    ) -> MessageAccepted:
        device = await self._connected_device(org_id, req.device_id)
        jid = to_whatsapp_jid(req.to)
        loc = {"latitude": req.latitude, "longitude": req.longitude, "name": req.name, "address": req.address}
        command = SendCommand(client_ref="", type=MessageType.LOCATION, to=jid, location=LocationPayload(**loc))
        return await self._dispatch(org_id, device, MessageType.LOCATION, jid, loc, command, client_ref)

    async def send_contact(
        self, org_id: uuid.UUID, req: SendContactRequest, *, client_ref: str | None
    ) -> MessageAccepted:
        device = await self._connected_device(org_id, req.device_id)
        jid = to_whatsapp_jid(req.to)
        contacts = [c.model_dump() for c in req.contacts]
        command = SendCommand(client_ref="", type=MessageType.CONTACT, to=jid, contacts=contacts)
        return await self._dispatch(
            org_id, device, MessageType.CONTACT, jid, {"contacts": contacts}, command, client_ref
        )

    async def send_poll(self, org_id: uuid.UUID, req: SendPollRequest, *, client_ref: str | None) -> MessageAccepted:
        device = await self._connected_device(org_id, req.device_id)
        jid = to_whatsapp_jid(req.to)
        poll = {"question": req.question, "options": req.options, "selectable_count": req.selectable_count}
        command = SendCommand(client_ref="", type=MessageType.POLL, to=jid, poll=PollPayload(**poll))
        return await self._dispatch(org_id, device, MessageType.POLL, jid, poll, command, client_ref)

    async def send_reaction(
        self, org_id: uuid.UUID, req: SendReactionRequest, *, client_ref: str | None
    ) -> MessageAccepted:
        device = await self._connected_device(org_id, req.device_id)
        jid = to_whatsapp_jid(req.to)
        command = SendCommand(
            client_ref="",
            type=MessageType.REACTION,
            to=jid,
            reaction=ReactionPayload(message_id=req.message_id, emoji=req.emoji),
        )
        return await self._dispatch(
            org_id,
            device,
            MessageType.REACTION,
            jid,
            {"message_id": req.message_id, "emoji": req.emoji},
            command,
            client_ref,
        )

    async def send_typing(self, org_id: uuid.UUID, device_id: uuid.UUID, to: str, state: str) -> None:
        device = await self._connected_device(org_id, device_id)
        await self.bridge.set_presence(device.id, to_whatsapp_jid(to), state)

    async def mark_read(
        self, org_id: uuid.UUID, device_id: uuid.UUID, *, message_id: uuid.UUID | None, chat_jid: str | None
    ) -> None:
        device = await self._connected_device(org_id, device_id)
        wa_ids: list[str] = []
        target_chat = chat_jid
        if message_id is not None:
            msg = await self.uow.messages.get_for_org_or_404(message_id, org_id)
            target_chat = msg.chat_jid
            if msg.wa_message_id:
                wa_ids.append(msg.wa_message_id)
            msg.status = MessageStatus.READ
        if target_chat:
            await self.bridge.mark_read(device.id, target_chat, wa_ids)
        await self.uow.commit()

    # ================================================================== read API
    async def list_messages(self, org_id: uuid.UUID, **filters: object):
        return await self.uow.messages.paginate(org_id, **filters)  # type: ignore[arg-type]

    async def list_conversations(self, org_id: uuid.UUID, *, device_id: uuid.UUID | None = None) -> list[Message]:
        return await self.uow.messages.list_conversations(org_id, device_id=device_id)

    async def list_groups(self, org_id: uuid.UUID, device_id: uuid.UUID) -> list[dict]:
        """List the WhatsApp groups the device participates in (via the bridge)."""
        device = await self._connected_device(org_id, device_id)
        return await self.bridge.list_groups(device.id)

    async def create_group(self, org_id: uuid.UUID, data: GroupCreateRequest) -> GroupCreatedResponse:
        """Create a WhatsApp group, add members (paced by the bridge), and post the welcome message."""
        device = await self._connected_device(org_id, data.device_id)
        valid: list[str] = []
        invalid: list[str] = []
        for member in data.members:
            try:
                valid.append(to_whatsapp_jid(member.phone))
            except ValidationAppError:
                invalid.append(member.phone)
        if not valid:
            raise ValidationAppError(
                "No valid phone numbers to add — use full international format (e.g. 919667008309).",
                code="no_valid_members",
                details={"invalid": invalid},
            )
        result = await self.bridge.create_group(
            device.id,
            subject=data.name,
            participants=valid,
            message=data.message,
            min_delay_ms=data.min_delay_seconds * 1000,
            max_delay_ms=data.max_delay_seconds * 1000,
        )
        self.uow.audit.record(
            action="group.create",
            organization_id=org_id,
            target_type="group",
            target_id=str(result.get("id", "")),
            metadata={
                "members": len(valid),
                "invalid": len(invalid),
                "delay_s": [data.min_delay_seconds, data.max_delay_seconds],
            },
        )
        await self.uow.commit()
        return GroupCreatedResponse(
            id=str(result.get("id", "")),
            subject=data.name,
            total=int(result.get("total", len(valid))),
            added_now=int(result.get("added_now", 0)),
            pending=int(result.get("pending", 0)),
            invalid=invalid,
        )

    async def get_message(self, org_id: uuid.UUID, message_id: uuid.UUID) -> Message:
        return await self.uow.messages.get_for_org_or_404(message_id, org_id)

    async def delete_message(self, org_id: uuid.UUID, message_id: uuid.UUID, *, for_everyone: bool) -> None:
        msg = await self.uow.messages.get_for_org_or_404(message_id, org_id)
        if for_everyone and msg.wa_message_id and msg.chat_jid:
            device = await self.uow.devices.get_for_org(msg.device_id, org_id)
            if device and device.is_connected:
                # Best-effort revoke-for-everyone via the bridge; local deletion proceeds regardless.
                try:
                    await self.bridge.send(
                        device.id,
                        SendCommand(
                            client_ref=f"revoke-{msg.id}",
                            type=MessageType.REACTION,
                            to=msg.chat_jid,
                            reaction=ReactionPayload(message_id=msg.wa_message_id, emoji="__revoke__"),
                        ),
                    )
                except Exception as exc:
                    logger.warning("bridge_revoke_failed", message_id=str(msg.id), error=str(exc))
        await self.uow.messages.delete(msg)
        await self.uow.commit()

    # ================================================================== inbound + status (event ingest)
    async def ingest_phone_outbound(self, device: Device, data: dict) -> Message | None:
        """Persist a message the owner sent from the phone itself (``message.sent_from_phone``).

        Only for devices that opted in (``meta.sync_phone_messages``). Not billed, no webhooks, no agents.
        """
        if not (device.meta or {}).get("sync_phone_messages"):
            return None
        wa_id = data.get("wa_message_id")
        if wa_id and await self.uow.messages.get_by_wa_id(device.id, wa_id) is not None:
            return None  # already known (e.g. an API send)
        payload = {k: v for k, v in data.items() if k in ("text", "caption", "chat_name") and v}
        payload["origin"] = "phone"
        if data.get("payload"):
            payload.update(data["payload"])
        message = Message(
            organization_id=device.organization_id,
            device_id=device.id,
            wa_message_id=wa_id,
            direction=MessageDirection.OUTBOUND,
            type=MessageType(data.get("type", "text")),
            chat_jid=data.get("chat_jid"),
            from_jid=device.wa_jid,
            to_jid=data.get("chat_jid"),
            payload=payload,
            status=MessageStatus.SENT,
            timestamp=_parse_ts(data.get("timestamp")),
        )
        self.uow.messages.add(message)
        await self.uow.flush()
        return message

    async def ingest_history(self, device: Device, items: list[dict]) -> int:
        """Import WhatsApp's link-time history sync (``history.sync``) for devices that mirror their chats.

        Rows keep their original time (``created_at`` = message time) so time-window searches work. Not billed,
        no webhooks, and never handed to agents - this is a read-only mirror of past conversations.
        """
        if not (device.meta or {}).get("sync_phone_messages"):
            return 0
        items = [i for i in items if isinstance(i, dict) and i.get("chat_jid")][:1000]
        known = await self.uow.messages.existing_wa_ids(
            device.id, [str(i["wa_message_id"]) for i in items if i.get("wa_message_id")]
        )
        added = 0
        for data in items:
            wa_id = data.get("wa_message_id")
            if wa_id in known:
                continue
            if wa_id:
                known.add(wa_id)
            from_me = bool(data.get("from_me"))
            payload = {
                k: v for k, v in data.items() if k in ("text", "caption", "push_name", "participant", "chat_name") and v
            }
            if data.get("payload"):
                payload.update(data["payload"])
            payload["origin"] = "history"
            try:
                msg_type = MessageType(data.get("type", "text"))
            except ValueError:
                msg_type = MessageType.TEXT
            ts = _parse_ts(data.get("timestamp"))
            message = Message(
                organization_id=device.organization_id,
                device_id=device.id,
                wa_message_id=wa_id,
                direction=MessageDirection.OUTBOUND if from_me else MessageDirection.INBOUND,
                type=msg_type,
                chat_jid=data["chat_jid"],
                from_jid=device.wa_jid if from_me else (data.get("participant") or data["chat_jid"]),
                to_jid=data["chat_jid"] if from_me else device.wa_jid,
                payload=payload,
                status=MessageStatus.SENT if from_me else MessageStatus.RECEIVED,
                timestamp=ts,
            )
            if ts is not None:
                message.created_at = ts
            self.uow.messages.add(message)
            added += 1
        await self.uow.flush()
        return added

    async def ingest_inbound(self, device: Device, data: dict) -> Message:
        """Persist an inbound message emitted by the bridge (``message.received``)."""
        msg_type = MessageType(data.get("type", "text"))
        payload = dict(data.get("payload", {k: v for k, v in data.items() if k in ("text", "caption")}))
        # Additive: keep the sender's display name and, in groups, the actual sender. The AI agent uses both;
        # webhook consumers just see two extra optional fields.
        for extra in ("push_name", "participant", "sender_pn"):
            if data.get(extra):
                payload.setdefault(extra, data[extra])
        message = Message(
            organization_id=device.organization_id,
            device_id=device.id,
            wa_message_id=data.get("wa_message_id"),
            direction=MessageDirection.INBOUND,
            type=msg_type,
            chat_jid=data.get("chat_jid") or data.get("from"),
            from_jid=data.get("from"),
            to_jid=device.wa_jid,
            payload=payload,
            status=MessageStatus.RECEIVED,
            timestamp=_parse_ts(data.get("timestamp")),
        )
        self.uow.messages.add(message)
        await self.uow.flush()

        media_info = data.get("media")
        if media_info and media_info.get("storage_key"):
            self.uow.media.add(
                Media(
                    organization_id=device.organization_id,
                    message_id=message.id,
                    storage_key=media_info["storage_key"],
                    mime_type=media_info.get("mime", "application/octet-stream"),
                    size_bytes=media_info.get("size", 0),
                    sha256=media_info.get("sha256"),
                    filename=media_info.get("filename"),
                    width=media_info.get("width"),
                    height=media_info.get("height"),
                    duration_ms=media_info.get("duration_ms"),
                    status="stored",  # type: ignore[arg-type]
                )
            )
        await self.uow.usage.increment(
            organization_id=device.organization_id, day=date.today(), metric=UsageMetric.MESSAGES_RECEIVED
        )
        return message

    async def apply_status(self, device: Device, data: dict) -> Message | None:
        """Apply a bridge ``message.status`` event to the matching outbound message."""
        wa_id = data.get("wa_message_id")
        client_ref = data.get("client_ref")
        message: Message | None = None
        if wa_id:
            message = await self.uow.messages.get_by_wa_id(device.id, wa_id)
        if message is None and client_ref:
            message = (
                await self.uow.messages.get_for_org(uuid.UUID(client_ref), device.organization_id)
                if _is_uuid(client_ref)
                else None
            )
        if message is None:
            return None
        status = data.get("status", "sent")
        with_map = {
            "sent": MessageStatus.SENT,
            "delivered": MessageStatus.DELIVERED,
            "read": MessageStatus.READ,
            "failed": MessageStatus.FAILED,
        }
        message.status = with_map.get(status, message.status)
        if status == "failed":
            message.error = data.get("error")
        if wa_id and not message.wa_message_id:
            message.wa_message_id = wa_id
        return message

    # ================================================================== internals
    async def _connected_device(self, org_id: uuid.UUID, device_id: uuid.UUID) -> Device:
        device = await self.uow.devices.get_for_org(device_id, org_id)
        if device is None:
            from app.core.errors import NotFoundError

            raise NotFoundError("Device not found")
        if device.status != DeviceStatus.CONNECTED:
            # The connection.update event can be lost (e.g. the control plane was briefly down when the phone
            # linked), leaving the device row stale. Reconcile against the bridge's ground truth before
            # rejecting: if the session is actually connected, sync the row and proceed.
            try:
                live = await self.bridge.get_session(device.id)
            except Exception:
                live = None
            if live is not None and live.status == "connected":
                device.status = DeviceStatus.CONNECTED
                device.last_seen_at = datetime.now(UTC)
                if live.phone:
                    device.phone_number = live.phone.lstrip("+")
                if live.wa_jid:
                    device.wa_jid = live.wa_jid
                await self.uow.commit()
            else:
                raise DeviceNotConnectedError(
                    f"Device is {device.status}, not connected", details={"status": device.status}
                )
        return device

    async def _check_quota(self, org_id: uuid.UUID) -> None:
        sub = await self.uow.subscriptions.get_for_org(org_id)
        if sub is None:
            return
        today = date.today()
        start = today.replace(day=1)
        used = await self.uow.usage.sum_metric(org_id, start, today, UsageMetric.MESSAGES_SENT)
        if used >= sub.plan.included_messages:
            raise QuotaExceededError(
                f"Monthly message quota reached ({sub.plan.included_messages})",
                code="message_quota",
                details={"limit": sub.plan.included_messages, "used": used},
            )

    async def _send_media(
        self,
        org_id: uuid.UUID,
        req: object,
        msg_type: MessageType,
        client_ref: str | None,
        *,
        caption: str | None = None,
        filename: str | None = None,
        extra: dict | None = None,
    ) -> MessageAccepted:
        device = await self._connected_device(org_id, req.device_id)  # type: ignore[attr-defined]
        jid = to_whatsapp_jid(req.to)  # type: ignore[attr-defined]
        media_ref, media_row = await self._resolve_media(
            org_id,
            device.id,
            req.media,
            filename=filename,  # type: ignore[attr-defined]
        )
        payload: dict = {"caption": caption, "filename": media_ref.filename, **(extra or {})}
        command = SendCommand(
            client_ref="",
            type=msg_type,
            to=jid,
            text=caption,
            media=media_ref,
            reply_to=getattr(req, "reply_to", None),
            mentions=getattr(req, "mentions", None),
        )
        accepted = await self._dispatch(org_id, device, msg_type, jid, payload, command, client_ref)
        if media_row is not None:
            media_row.message_id = accepted.message_id
            await self.uow.commit()
        return accepted

    async def _resolve_media(
        self, org_id: uuid.UUID, device_id: uuid.UUID, media: MediaInput, *, filename: str | None
    ) -> tuple[MediaRef, Media | None]:
        if media.media_id is not None:
            row = await self.uow.media.get_for_org_or_404(media.media_id, org_id)
            url = await self.storage.presigned_get_url(row.storage_key)
            return MediaRef(url=url, mime=row.mime_type, filename=filename or row.filename), None
        if media.url is not None:
            return MediaRef(url=media.url, mime=media.mime, filename=filename or media.filename), None
        # base64 → decode, store, create a Media row (linked to the message after dispatch).
        try:
            raw = base64.b64decode(media.base64, validate=True)  # type: ignore[arg-type]
        except (binascii.Error, ValueError) as exc:
            raise ValidationAppError("Invalid base64 media payload", code="media_invalid") from exc
        mime = media.mime or "application/octet-stream"
        key = build_object_key(org_id, device_id, filename or media.filename or "file.bin")
        stored = await self.storage.put(key, raw, content_type=mime)
        row = Media(
            organization_id=org_id,
            storage_key=key,
            mime_type=mime,
            size_bytes=stored.size_bytes,
            sha256=stored.sha256,
            filename=filename or media.filename,
            status="stored",  # type: ignore[arg-type]
        )
        self.uow.media.add(row)
        await self.uow.flush()
        url = await self.storage.presigned_get_url(key)
        return MediaRef(url=url, mime=mime, filename=row.filename), row

    async def _dispatch(
        self,
        org_id: uuid.UUID,
        device: Device,
        msg_type: MessageType,
        to_jid: str,
        payload: dict,
        command: SendCommand,
        client_ref: str | None,
    ) -> MessageAccepted:
        # 1) Idempotency replay.
        if client_ref:
            existing = await self.uow.messages.get_by_client_ref(org_id, client_ref)
            if existing is not None:
                return MessageAccepted(
                    message_id=existing.id,
                    wa_message_id=existing.wa_message_id,
                    status=existing.status,
                    to=to_jid,
                )
        # 2) Quota.
        await self._check_quota(org_id)

        # 3) Persist queued and commit before the network call.
        message = Message(
            organization_id=org_id,
            device_id=device.id,
            direction=MessageDirection.OUTBOUND,
            type=msg_type,
            chat_jid=to_jid,
            to_jid=to_jid,
            from_jid=device.wa_jid,
            client_ref=client_ref,
            payload={k: v for k, v in payload.items() if v is not None},
            status=MessageStatus.QUEUED,
            timestamp=datetime.now(UTC),
        )
        self.uow.messages.add(message)
        await self.uow.flush()
        command.client_ref = client_ref or str(message.id)
        await self.uow.commit()

        # 4) Send via bridge; update terminal state.
        from app.core.errors import BridgeUnavailableError

        try:
            result = await self.bridge.send(device.id, command)
        except BridgeUnavailableError:
            message.status = MessageStatus.FAILED
            message.error = "bridge_unavailable"
            await self.uow.commit()
            raise
        message.wa_message_id = result.wa_message_id
        message.status = _coerce_status(result.status)
        await self.uow.usage.increment(organization_id=org_id, day=date.today(), metric=UsageMetric.MESSAGES_SENT)
        await self.uow.commit()
        return MessageAccepted(
            message_id=message.id, wa_message_id=message.wa_message_id, status=message.status, to=to_jid
        )


def _parse_ts(value: object) -> datetime | None:
    if value is None:
        return None
    try:
        if isinstance(value, int | float):
            return datetime.fromtimestamp(float(value), tz=UTC)
        return datetime.fromisoformat(str(value))
    except (ValueError, OSError):
        return None


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except (ValueError, TypeError):
        return False


def _coerce_status(value: str) -> MessageStatus:
    """Map a bridge-reported status string onto the enum, defaulting to SENT for unknown values."""
    try:
        return MessageStatus(value)
    except ValueError:
        return MessageStatus.SENT
