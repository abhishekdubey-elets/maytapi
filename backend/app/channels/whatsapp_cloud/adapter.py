"""Meta WhatsApp Cloud API adapter (Graph API).

Documented endpoints used:
  POST /{version}/{phone_number_id}/messages   text, interactive buttons, templates, mark-as-read (+ typing)
  GET  /{version}/{media_id}                   resolve a media URL; GET <url> downloads it (same bearer token)
"""

from __future__ import annotations

import hmac
from collections.abc import Mapping
from typing import Any

import httpx
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter

from app.channels.base import Button, ChannelAdapter, ChannelSendError, ParsedWebhook
from app.channels.whatsapp_cloud.parser import CHANNEL, parse_webhook
from app.channels.whatsapp_cloud.signature import verify_meta_signature
from app.core.config import Settings, settings
from app.core.logging import get_logger

logger = get_logger("whatsapp_cloud")

# Graph/WhatsApp error codes worth retrying with backoff (throttling / transient platform errors).
_RETRYABLE_CODES = {1, 2, 4, 17, 80007, 130429, 131000, 131016, 131056}
_INTERACTIVE_BODY_MAX = 1024


def _retryable(exc: BaseException) -> bool:
    return isinstance(exc, ChannelSendError) and exc.retryable


class WhatsAppCloudAdapter(ChannelAdapter):
    channel = CHANNEL
    max_text_length = 4096

    def __init__(self, config: Settings | None = None, http: httpx.AsyncClient | None = None) -> None:
        self._cfg = config or settings
        self._base = f"{self._cfg.whatsapp_cloud_api_base_url.rstrip('/')}/{self._cfg.whatsapp_cloud_api_version}"
        self._http = http

    @property
    def configured(self) -> bool:
        cfg = self._cfg
        return bool(
            cfg.whatsapp_cloud_access_token
            and cfg.whatsapp_cloud_phone_number_id
            and cfg.whatsapp_cloud_app_secret
            and cfg.whatsapp_cloud_verify_token
        )

    # ------------------------------------------------------------------ inbound
    def verify_subscription(self, params: Mapping[str, str]) -> str | None:
        expected = self._cfg.whatsapp_cloud_verify_token
        provided = params.get("hub.verify_token", "")
        if (
            expected
            and params.get("hub.mode") == "subscribe"
            and hmac.compare_digest(provided.encode(), expected.encode())
        ):
            return params.get("hub.challenge", "")
        return None

    def verify_signature(self, headers: Mapping[str, str], raw_body: bytes) -> bool:
        return verify_meta_signature(self._cfg.whatsapp_cloud_app_secret, raw_body, headers.get("x-hub-signature-256"))

    def parse_event(self, payload: dict[str, Any]) -> ParsedWebhook:
        return parse_webhook(payload, phone_number_id=self._cfg.whatsapp_cloud_phone_number_id or None)

    async def download_media(self, media_id: str, *, max_bytes: int = 5_000_000) -> tuple[bytes, str]:
        meta = await self._request("GET", f"{self._base}/{media_id}")
        if int(meta.get("file_size") or 0) > max_bytes:
            raise ChannelSendError("media too large", retryable=False)
        async with self._client() as client:
            resp = await client.get(meta["url"], headers=self._auth())
        if resp.status_code >= 400:
            raise ChannelSendError(f"media download HTTP {resp.status_code}", retryable=resp.status_code >= 500)
        if len(resp.content) > max_bytes:
            raise ChannelSendError("media too large", retryable=False)
        return resp.content, meta.get("mime_type") or "application/octet-stream"

    # ------------------------------------------------------------------ outbound
    async def send_text(self, to: str, text: str) -> list[str]:
        ids: list[str] = []
        for part in self.split_text(text):
            ids += await self._send(
                {
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": to,
                    "type": "text",
                    "text": {"preview_url": False, "body": part},
                }
            )
        return ids

    async def send_buttons(self, to: str, text: str, buttons: list[Button]) -> list[str]:
        ids: list[str] = []
        body = text
        if len(text) > _INTERACTIVE_BODY_MAX:  # long context goes first as plain text
            ids += await self.send_text(to, text)
            body = "Please choose:"
        ids += await self._send(
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to,
                "type": "interactive",
                "interactive": {
                    "type": "button",
                    "body": {"text": body},
                    "action": {
                        "buttons": [{"type": "reply", "reply": {"id": b.id, "title": b.title}} for b in buttons[:3]]
                    },
                },
            }
        )
        return ids

    async def send_template(
        self, to: str, *, name: str, language: str = "en_US", components: list[dict[str, Any]] | None = None
    ) -> list[str]:
        """Business-initiated messages outside the 24h session window (proactive notifications)."""
        template: dict[str, Any] = {"name": name, "language": {"code": language}}
        if components:
            template["components"] = components
        return await self._send({"messaging_product": "whatsapp", "to": to, "type": "template", "template": template})

    async def mark_as_read(self, external_message_id: str, *, typing: bool = False) -> None:
        body: dict[str, Any] = {"messaging_product": "whatsapp", "status": "read", "message_id": external_message_id}
        if typing:
            body["typing_indicator"] = {"type": "text"}
        try:
            await self._request("POST", self._messages_url, json=body)
        except ChannelSendError as exc:  # receipts are best effort
            logger.info("whatsapp_cloud_mark_read_failed", error=str(exc))

    # ------------------------------------------------------------------ internals
    @property
    def _messages_url(self) -> str:
        return f"{self._base}/{self._cfg.whatsapp_cloud_phone_number_id}/messages"

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._cfg.whatsapp_cloud_access_token}"}

    def _client(self) -> httpx.AsyncClient:
        return self._http or httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0))

    async def _send(self, body: dict[str, Any]) -> list[str]:
        # Sends are not idempotent: only failures Meta definitely did not accept are retried.
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(3),
            wait=wait_exponential_jitter(initial=0.5, max=8),
            retry=retry_if_exception(_retryable),
            reraise=True,
        ):
            with attempt:
                data = await self._request("POST", self._messages_url, json=body)
        return [m["id"] for m in data.get("messages", []) if m.get("id")]

    async def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        if not self._cfg.whatsapp_cloud_access_token:
            raise ChannelSendError("WhatsApp Cloud API is not configured", retryable=False)
        try:
            if self._http is not None:
                resp = await self._http.request(method, url, headers=self._auth(), **kwargs)
            else:
                async with self._client() as client:
                    resp = await client.request(method, url, headers=self._auth(), **kwargs)
        except httpx.TimeoutException as exc:
            # A timed-out POST may have been delivered: only GETs are safe to retry.
            raise ChannelSendError("WhatsApp API timeout", retryable=method == "GET") from exc
        except httpx.TransportError as exc:
            raise ChannelSendError(f"WhatsApp API transport error: {type(exc).__name__}", retryable=True) from exc
        if resp.status_code < 400:
            return resp.json() if resp.content else {}
        code, message = None, f"HTTP {resp.status_code}"
        try:
            err = resp.json().get("error", {})
            code, message = err.get("code"), f"{err.get('code')}: {err.get('message', '')}"[:300]
        except ValueError:
            pass
        retryable = resp.status_code == 429 or resp.status_code >= 500 or code in _RETRYABLE_CODES
        logger.warning("whatsapp_cloud_api_error", status=resp.status_code, code=code, retryable=retryable)
        raise ChannelSendError(message, retryable=retryable, code=code)


_adapter: WhatsAppCloudAdapter | None = None


def get_whatsapp_cloud() -> WhatsAppCloudAdapter:
    global _adapter
    if _adapter is None:
        _adapter = WhatsAppCloudAdapter()
    return _adapter


def set_whatsapp_cloud(adapter: WhatsAppCloudAdapter | None) -> None:
    global _adapter
    _adapter = adapter
