"""API key creation and scope-enforcement tests."""

from __future__ import annotations

import httpx


async def test_create_list_and_scope_enforcement(client: httpx.AsyncClient, registered: dict) -> None:
    # Create a key limited to sending messages only.
    resp = await client.post(
        "/api/v1/apikeys",
        json={"name": "send-only", "scopes": ["messages:send"]},
        headers=registered["headers"],
    )
    assert resp.status_code == 201, resp.text
    secret = resp.json()["secret"]
    assert secret.startswith("om_live_")

    listing = await client.get("/api/v1/apikeys", headers=registered["headers"])
    assert listing.status_code == 200
    assert any(k["name"] == "send-only" for k in listing.json())

    key_headers = {"Authorization": f"Bearer {secret}"}
    # Missing devices:read -> 403.
    forbidden = await client.get("/api/v1/devices", headers=key_headers)
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "permission_denied"


async def test_key_with_devices_scope_can_read(client: httpx.AsyncClient, registered: dict) -> None:
    resp = await client.post(
        "/api/v1/apikeys",
        json={"name": "reader", "scopes": ["devices:read", "messages:send"]},
        headers=registered["headers"],
    )
    secret = resp.json()["secret"]
    ok = await client.get("/api/v1/devices", headers={"Authorization": f"Bearer {secret}"})
    assert ok.status_code == 200
    assert isinstance(ok.json(), list)


async def test_revoked_key_rejected(client: httpx.AsyncClient, registered: dict) -> None:
    created = await client.post(
        "/api/v1/apikeys",
        json={"name": "temp", "scopes": ["devices:read"]},
        headers=registered["headers"],
    )
    key_id = created.json()["id"]
    secret = created.json()["secret"]
    await client.delete(f"/api/v1/apikeys/{key_id}", headers=registered["headers"])
    resp = await client.get("/api/v1/devices", headers={"Authorization": f"Bearer {secret}"})
    assert resp.status_code == 401
