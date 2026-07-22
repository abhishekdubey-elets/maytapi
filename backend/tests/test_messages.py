"""Message send + idempotency + listing tests (with the fake bridge)."""

from __future__ import annotations

import uuid

import httpx


async def test_send_message_marks_sent(client: httpx.AsyncClient, connected_device: dict, bridge) -> None:
    resp = await client.post(
        "/api/v1/messages/sendMessage",
        json={
            "device_id": connected_device["device_id"],
            "to": "14155551234@s.whatsapp.net",
            "text": "Hello from tests",
        },
        headers=connected_device["headers"],
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["status"] == "sent"
    assert body["wa_message_id"]
    # The fake bridge actually received the send.
    assert any(cmd.text == "Hello from tests" for _, cmd in bridge.sent)


async def test_send_is_idempotent(client: httpx.AsyncClient, connected_device: dict) -> None:
    key = str(uuid.uuid4())
    payload = {
        "device_id": connected_device["device_id"],
        "to": "14155551234@s.whatsapp.net",
        "text": "Only once",
    }
    r1 = await client.post(
        "/api/v1/messages/sendMessage",
        json=payload,
        headers={**connected_device["headers"], "Idempotency-Key": key},
    )
    r2 = await client.post(
        "/api/v1/messages/sendMessage",
        json=payload,
        headers={**connected_device["headers"], "Idempotency-Key": key},
    )
    assert r1.status_code == 202 and r2.status_code == 202
    assert r1.json()["message_id"] == r2.json()["message_id"]


async def test_send_to_disconnected_device_conflicts(
    client: httpx.AsyncClient, registered: dict
) -> None:
    created = await client.post(
        "/api/v1/devices", json={"name": "Idle"}, headers=registered["headers"]
    )
    device_id = created.json()["id"]  # never connected
    resp = await client.post(
        "/api/v1/messages/sendMessage",
        json={"device_id": device_id, "to": "14155551234@s.whatsapp.net", "text": "hi"},
        headers=registered["headers"],
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "device_not_connected"


async def test_list_messages_returns_sent(client: httpx.AsyncClient, connected_device: dict) -> None:
    await client.post(
        "/api/v1/messages/sendMessage",
        json={
            "device_id": connected_device["device_id"],
            "to": "14155551234@s.whatsapp.net",
            "text": "listed message",
        },
        headers=connected_device["headers"],
    )
    listing = await client.get(
        "/api/v1/messages?direction=outbound&limit=10", headers=connected_device["headers"]
    )
    assert listing.status_code == 200
    data = listing.json()["data"]
    assert any(m["payload"].get("text") == "listed message" for m in data)
