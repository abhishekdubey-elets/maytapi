"""HTTP client for the WhatsApp bridge (command side of the protocol).

Thin, typed, and resilient: connection/timeout errors surface as :class:`BridgeUnavailableError` so callers
return a clean 503 rather than leaking httpx internals. Retries idempotent GETs with exponential backoff.
"""

from __future__ import annotations

import uuid

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import settings
from app.core.errors import BridgeUnavailableError
from app.core.logging import get_logger
from app.infra.bridge.schemas import BridgeSessionStatus, SendCommand, SendResult

logger = get_logger("bridge")


class BridgeClient:
    """Client for a single bridge cluster. Node routing (affinity) is handled server-side by the bridge."""

    def __init__(self, base_url: str | None = None, token: str | None = None, timeout: float = 15.0) -> None:
        self._base_url = (base_url or settings.bridge_url).rstrip("/")
        self._token = token or settings.bridge_internal_token
        self._timeout = timeout

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._timeout,
            headers={"Authorization": f"Bearer {self._token}"},
        )

    async def _request(self, method: str, path: str, *, json: dict | None = None) -> dict:
        try:
            async with self._client() as client:
                resp = await client.request(method, path, json=json)
        except (httpx.ConnectError, httpx.TimeoutException, httpx.TransportError) as exc:
            logger.warning("bridge_unreachable", path=path, error=str(exc))
            raise BridgeUnavailableError("WhatsApp bridge is unreachable") from exc
        if resp.status_code >= 500:
            raise BridgeUnavailableError(f"Bridge error {resp.status_code}")
        if resp.status_code >= 400:
            detail = _safe_json(resp).get("error", resp.text)
            raise BridgeUnavailableError(f"Bridge rejected request: {detail}", status_code=502)
        return _safe_json(resp)

    # --- session lifecycle -------------------------------------------------
    async def create_session(self, device_id: uuid.UUID, org_id: uuid.UUID) -> dict:
        return await self._request("POST", "/sessions", json={"device_id": str(device_id), "org_id": str(org_id)})

    @retry(
        retry=retry_if_exception_type(BridgeUnavailableError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.3, max=3),
        reraise=True,
    )
    async def get_session(self, device_id: uuid.UUID) -> BridgeSessionStatus:
        data = await self._request("GET", f"/sessions/{device_id}")
        return BridgeSessionStatus.model_validate(data)

    async def reconnect(self, device_id: uuid.UUID) -> dict:
        return await self._request("POST", f"/sessions/{device_id}/reconnect")

    async def logout(self, device_id: uuid.UUID) -> dict:
        return await self._request("POST", f"/sessions/{device_id}/logout")

    async def delete_session(self, device_id: uuid.UUID) -> dict:
        return await self._request("DELETE", f"/sessions/{device_id}")

    # --- messaging ---------------------------------------------------------
    async def send(self, device_id: uuid.UUID, command: SendCommand) -> SendResult:
        data = await self._request("POST", f"/sessions/{device_id}/send", json=command.model_dump(exclude_none=True))
        return SendResult.model_validate(data)

    async def set_presence(self, device_id: uuid.UUID, to: str, state: str) -> dict:
        return await self._request("POST", f"/sessions/{device_id}/presence", json={"to": to, "state": state})

    async def mark_read(self, device_id: uuid.UUID, chat_jid: str, message_ids: list[str]) -> dict:
        return await self._request(
            "POST", f"/sessions/{device_id}/read", json={"chat_jid": chat_jid, "message_ids": message_ids}
        )

    async def list_groups(self, device_id: uuid.UUID) -> list[dict]:
        data = await self._request("GET", f"/sessions/{device_id}/groups")
        return data.get("groups", [])

    async def create_group(
        self,
        device_id: uuid.UUID,
        *,
        subject: str,
        participants: list[str],
        message: str | None,
        min_delay_ms: int,
        max_delay_ms: int,
    ) -> dict:
        return await self._request(
            "POST",
            f"/sessions/{device_id}/groups",
            json={
                "subject": subject,
                "participants": participants,
                "message": message,
                "min_delay_ms": min_delay_ms,
                "max_delay_ms": max_delay_ms,
            },
        )

    async def health(self) -> dict:
        return await self._request("GET", "/health")


def _safe_json(resp: httpx.Response) -> dict:
    try:
        return resp.json()
    except Exception:
        return {}


_default_client: BridgeClient | None = None


def get_bridge_client() -> BridgeClient:
    global _default_client
    if _default_client is None:
        _default_client = BridgeClient()
    return _default_client
