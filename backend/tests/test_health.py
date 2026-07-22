"""Health and readiness endpoint tests."""

from __future__ import annotations

import httpx


async def test_health(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


async def test_ready(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["redis"] == "ok"


async def test_root_and_version(client: httpx.AsyncClient) -> None:
    assert (await client.get("/")).status_code == 200
    v = await client.get("/version")
    assert v.status_code == 200
    assert "version" in v.json()
