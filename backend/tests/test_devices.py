"""Device lifecycle tests (with the fake bridge)."""

from __future__ import annotations

import httpx


async def test_create_device_and_get_qr(client: httpx.AsyncClient, registered: dict) -> None:
    created = await client.post(
        "/api/v1/devices", json={"name": "My Phone"}, headers=registered["headers"]
    )
    assert created.status_code == 201, created.text
    device_id = created.json()["id"]
    assert created.json()["name"] == "My Phone"

    qr = await client.get(f"/api/v1/devices/{device_id}/qr", headers=registered["headers"])
    assert qr.status_code == 200
    body = qr.json()
    assert body["qr"] == "2@FAKEQRPAYLOAD"
    assert body["qr_svg"].startswith("<")


async def test_connection_event_marks_connected(
    client: httpx.AsyncClient, connected_device: dict
) -> None:
    status = await client.get(
        f"/api/v1/devices/{connected_device['device_id']}/status",
        headers=connected_device["headers"],
    )
    assert status.status_code == 200
    assert status.json()["status"] == "connected"
    assert status.json()["phone"] == "14155550000"


async def test_cross_tenant_device_not_visible(
    client: httpx.AsyncClient, connected_device: dict
) -> None:
    # Register a *second*, unrelated org — it must not see the first org's device.
    import uuid

    other = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"other-{uuid.uuid4().hex[:8]}@example.com",
            "password": "Sup3rSecret!",
            "full_name": "Other",
            "organization_name": "Other Org",
        },
    )
    other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
    resp = await client.get(
        f"/api/v1/devices/{connected_device['device_id']}", headers=other_headers
    )
    assert resp.status_code == 404
