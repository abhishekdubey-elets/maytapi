"""Authentication flow tests."""

from __future__ import annotations

import httpx


async def test_register_returns_tokens_and_me(client: httpx.AsyncClient, registered: dict) -> None:
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {registered['access']}"})
    assert me.status_code == 200
    body = me.json()
    assert body["user"]["email"] == registered["email"]
    assert body["memberships"][0]["role"] == "owner"


async def test_duplicate_email_conflicts(client: httpx.AsyncClient, registered: dict) -> None:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": registered["email"],
            "password": "Sup3rSecret!",
            "full_name": "Dupe",
            "organization_name": "Dupe Org",
        },
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "email_taken"


async def test_login_wrong_password(client: httpx.AsyncClient, registered: dict) -> None:
    resp = await client.post(
        "/api/v1/auth/login", json={"email": registered["email"], "password": "nope"}
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "invalid_credentials"


async def test_login_success(client: httpx.AsyncClient, registered: dict) -> None:
    resp = await client.post(
        "/api/v1/auth/login", json={"email": registered["email"], "password": "Sup3rSecret!"}
    )
    assert resp.status_code == 200
    assert resp.json()["access_token"]


async def test_refresh_rotation_revokes_old(client: httpx.AsyncClient, registered: dict) -> None:
    r1 = await client.post("/api/v1/auth/refresh", json={"refresh_token": registered["refresh"]})
    assert r1.status_code == 200
    # The old refresh token must no longer work (rotation).
    r2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": registered["refresh"]})
    assert r2.status_code == 401


async def test_unauthenticated_me_is_401(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/auth/me")).status_code == 401
