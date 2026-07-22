"""Webhook endpoint + inbound event fan-out tests."""

from __future__ import annotations

import uuid

import httpx


async def test_create_endpoint_returns_secret_once(
    client: httpx.AsyncClient, registered: dict
) -> None:
    resp = await client.post(
        "/api/v1/webhooks/endpoints",
        json={"url": "https://example.com/hook", "events": ["*"]},
        headers=registered["headers"],
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["secret"].startswith("whsec_")

    listing = await client.get("/api/v1/webhooks/endpoints", headers=registered["headers"])
    assert listing.status_code == 200
    # Listing must NOT leak the secret.
    assert "secret" not in listing.json()[0]


async def test_inbound_message_persists_and_creates_delivery(
    client: httpx.AsyncClient, connected_device: dict
) -> None:
    # Subscribe an endpoint to message.received.
    await client.post(
        "/api/v1/webhooks/endpoints",
        json={"url": "https://example.com/hook", "events": ["message.received"]},
        headers=connected_device["headers"],
    )

    # The bridge delivers an inbound message.
    event = {
        "id": f"evt_{uuid.uuid4().hex}",
        "type": "message.received",
        "device_id": connected_device["device_id"],
        "data": {
            "wa_message_id": f"wamid.{uuid.uuid4().hex[:10]}",
            "type": "text",
            "from": "14155559999@s.whatsapp.net",
            "chat_jid": "14155559999@s.whatsapp.net",
            "text": "incoming!",
        },
    }
    ingest = await client.post(
        "/internal/bridge/events",
        json=event,
        headers={"Authorization": "Bearer test-bridge-token"},
    )
    assert ingest.status_code == 200, ingest.text

    # The inbound message is persisted.
    inbound = await client.get(
        "/api/v1/messages?direction=inbound&limit=10", headers=connected_device["headers"]
    )
    assert any(m["payload"].get("text") == "incoming!" for m in inbound.json()["data"])

    # A webhook delivery row was created for the subscribed endpoint.
    deliveries = await client.get("/api/v1/webhooks/deliveries", headers=connected_device["headers"])
    assert deliveries.status_code == 200
    assert len(deliveries.json()["data"]) >= 1


async def test_internal_endpoint_requires_bridge_token(client: httpx.AsyncClient) -> None:
    resp = await client.post(
        "/internal/bridge/events",
        json={"id": "e", "type": "qr.updated", "device_id": str(uuid.uuid4()), "data": {}},
    )
    assert resp.status_code == 401
