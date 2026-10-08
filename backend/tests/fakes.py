"""In-memory fakes for external dependencies (bridge) used across the test suite."""

from __future__ import annotations

import uuid

from app.infra.bridge.schemas import BridgeSessionStatus, SendCommand, SendResult


class FakeBridge:
    """A stand-in for the WhatsApp bridge that records calls and returns canned responses."""

    def __init__(self) -> None:
        self.created: list[str] = []
        self.sent: list[tuple[str, SendCommand]] = []
        self.presence: list[tuple[str, str, str]] = []
        self.read: list[tuple[str, str, list[str]]] = []
        self.qr = "2@FAKEQRPAYLOAD"
        self.connected = False
        self.groups: list[dict] = []

    async def create_session(self, device_id: uuid.UUID, org_id: uuid.UUID) -> dict:
        self.created.append(str(device_id))
        return {"status": "qr"}

    async def get_session(self, device_id: uuid.UUID) -> BridgeSessionStatus:
        if self.connected:
            return BridgeSessionStatus(status="connected", phone="14155550000")
        return BridgeSessionStatus(status="qr", qr=self.qr)

    async def reconnect(self, device_id: uuid.UUID) -> dict:
        return {"ok": True}

    async def logout(self, device_id: uuid.UUID) -> dict:
        return {"ok": True}

    async def delete_session(self, device_id: uuid.UUID) -> dict:
        return {"ok": True}

    async def send(self, device_id: uuid.UUID, command: SendCommand) -> SendResult:
        self.sent.append((str(device_id), command))
        return SendResult(wa_message_id=f"wamid.{uuid.uuid4().hex[:12]}", status="sent")

    async def set_presence(self, device_id: uuid.UUID, to: str, state: str) -> dict:
        self.presence.append((str(device_id), to, state))
        return {"ok": True}

    async def mark_read(self, device_id: uuid.UUID, chat_jid: str, message_ids: list[str]) -> dict:
        self.read.append((str(device_id), chat_jid, message_ids))
        return {"ok": True}

    async def list_groups(self, device_id: uuid.UUID) -> list[dict]:
        return list(self.groups)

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
        return {
            "id": f"{uuid.uuid4().hex[:18]}@g.us",
            "subject": subject,
            "total": len(participants),
            "added_now": min(1, len(participants)),
            "pending": max(0, len(participants) - 1),
        }

    async def health(self) -> dict:
        return {"ok": True, "sessions": len(self.created)}
