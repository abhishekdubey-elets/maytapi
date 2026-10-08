"""Parse WhatsApp Cloud API webhooks (field ``messages``) into normalized messages and delivery updates.

Defensive by design: malformed items are skipped, never raised, so one bad item can't block a batch.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.channels.base import Attachment, DeliveryUpdate, InboundMessage, ParsedWebhook
from app.core.logging import get_logger

logger = get_logger("whatsapp_cloud.parser")

CHANNEL = "whatsapp"
_MEDIA = {"image", "document", "audio", "video", "sticker"}
_SUPPORTED_MEDIA = {"image", "document"}  # voice/video arrive in a later phase
_IGNORED = {"reaction", "system", "ephemeral", "order", "request_welcome"}


def _ts(raw: Any) -> datetime:
    try:
        return datetime.fromtimestamp(int(raw), tz=UTC)
    except (TypeError, ValueError, OverflowError):
        return datetime.now(UTC)


def parse_webhook(payload: dict[str, Any], *, phone_number_id: str | None = None) -> ParsedWebhook:
    result = ParsedWebhook()
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return result
    for entry in payload.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            if (change or {}).get("field") != "messages":
                continue
            value = change.get("value") or {}
            metadata = value.get("metadata") or {}
            if phone_number_id and metadata.get("phone_number_id") not in (None, phone_number_id):
                continue  # another number on the same Meta app
            names = {
                c.get("wa_id"): (c.get("profile") or {}).get("name")
                for c in value.get("contacts") or []
                if isinstance(c, dict)
            }
            for raw in value.get("messages") or []:
                try:
                    msg = _message(raw, names)
                except Exception:
                    logger.warning("whatsapp_cloud_parse_failed", exc_info=True)
                    continue
                if msg is not None:
                    result.messages.append(msg)
            for raw in value.get("statuses") or []:
                if isinstance(raw, dict) and raw.get("id") and raw.get("status"):
                    errors = raw.get("errors") or []
                    error = None
                    if errors and isinstance(errors[0], dict):
                        error = f"{errors[0].get('code')}: {errors[0].get('title') or errors[0].get('message')}"
                    result.deliveries.append(
                        DeliveryUpdate(
                            channel=CHANNEL,
                            external_message_id=raw["id"],
                            status=str(raw["status"]),
                            timestamp=_ts(raw.get("timestamp")),
                            error=error,
                        )
                    )
    return result


def _message(raw: dict[str, Any], names: dict[Any, Any]) -> InboundMessage | None:
    msg_id, sender, msg_type = raw.get("id"), raw.get("from"), raw.get("type") or "unknown"
    if not msg_id or not sender or msg_type in _IGNORED:
        return None
    text, button_id = "", None
    attachments: list[Attachment] = []
    supported, reason = True, None

    if msg_type == "text":
        text = (raw.get("text") or {}).get("body", "")
    elif msg_type in _MEDIA:
        media = raw.get(msg_type) or {}
        attachments.append(
            Attachment(
                kind=msg_type,
                media_ref=media.get("id"),
                mime_type=media.get("mime_type"),
                filename=media.get("filename"),
                caption=media.get("caption"),
            )
        )
        text = media.get("caption") or ""
        if msg_type not in _SUPPORTED_MEDIA:
            supported, reason = False, f"{msg_type} messages"
    elif msg_type == "interactive":
        inter = raw.get("interactive") or {}
        reply = inter.get("button_reply") or inter.get("list_reply") or {}
        text, button_id = reply.get("title") or "", reply.get("id")
    elif msg_type == "button":  # template quick-reply
        btn = raw.get("button") or {}
        text, button_id = btn.get("text") or "", btn.get("payload")
    elif msg_type == "location":
        loc = raw.get("location") or {}
        text = f"[Shared location: {loc.get('latitude')}, {loc.get('longitude')}]"
    else:
        supported, reason = False, f"'{msg_type}' messages"

    return InboundMessage(
        channel=CHANNEL,
        external_message_id=msg_id,
        sender_external_id=str(sender),
        sender_phone="".join(ch for ch in str(sender) if ch.isdigit()) or None,
        sender_name=names.get(sender),
        text=text or "",
        attachments=attachments,
        timestamp=_ts(raw.get("timestamp")),
        button_id=button_id,
        reply_to_external_id=(raw.get("context") or {}).get("id"),
        is_supported=supported,
        unsupported_reason=reason,
        metadata={"type": msg_type},
    )
