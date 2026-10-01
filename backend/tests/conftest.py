"""Pytest fixtures.

Boots the real FastAPI app against a real Postgres (schema created from the ORM metadata), with Redis faked
in-memory and the WhatsApp bridge replaced by :class:`tests.fakes.FakeBridge`. Env is configured here — before
any ``app`` import — so settings pick it up.
"""

from __future__ import annotations

import asyncio
import base64
import os
import uuid

# --- Environment MUST be set before importing app modules ---------------------------------------
os.environ.setdefault("OPENMAYTAPI_ENV", "test")
os.environ.setdefault("OPENMAYTAPI_SECRET_KEY", "test-secret-key-please-change-1234567890")
os.environ.setdefault("OPENMAYTAPI_ENCRYPTION_KEY", base64.urlsafe_b64encode(b"0" * 32).decode())
os.environ.setdefault("OPENMAYTAPI_DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5544/omtest")
os.environ.setdefault("OPENMAYTAPI_STORAGE_BACKEND", "local")
os.environ.setdefault("OPENMAYTAPI_LOCAL_STORAGE_DIR", os.path.join(os.getcwd(), ".pytest-media"))
os.environ.setdefault("OPENMAYTAPI_BRIDGE_INTERNAL_TOKEN", "test-bridge-token")
os.environ.setdefault("OPENMAYTAPI_PROMETHEUS_ENABLED", "false")
# AI agent: deterministic providers - the suite never needs OpenAI/Anthropic credentials or network access.
os.environ.setdefault("OPENMAYTAPI_LLM_PROVIDER", "mock")
os.environ.setdefault("OPENMAYTAPI_EMBEDDING_PROVIDER", "mock")
# The hashing embedder is lexical, so its cosine scores run lower than a real embedding model's.
os.environ.setdefault("OPENMAYTAPI_RAG_MIN_SIMILARITY", "0.1")

import app.infra.bridge.client as bridge_client_module
import app.infra.redis as redis_module
import fakeredis.aioredis
import httpx
import pytest
from app.db.session import get_engine
from app.db.uow import UnitOfWork
from app.models import Base
from app.services.bootstrap import bootstrap_all
from sqlalchemy import text

from tests.fakes import FakeBridge

BRIDGE_TOKEN = "test-bridge-token"


@pytest.fixture(scope="session", autouse=True)
def _patch_infra():
    """Replace Redis with an in-memory fake and the bridge with a canned fake for the whole session."""
    redis_module._client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    fake = FakeBridge()
    bridge_client_module._default_client = fake
    yield fake


@pytest.fixture(scope="session")
def bridge(_patch_infra) -> FakeBridge:
    return _patch_infra


@pytest.fixture(scope="session", autouse=True)
def _database():
    """(Re)create the schema and seed reference data once per session.

    Runs on its own throwaway loop; the engine uses a NullPool in the test env so per-test event loops each
    open fresh connections without reusing a loop-bound one.
    """

    async def _prepare() -> None:
        last: Exception | None = None
        for _ in range(30):
            try:
                async with get_engine().begin() as conn:
                    await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))  # AI agent embeddings
                    await conn.run_sync(Base.metadata.drop_all)
                    await conn.run_sync(Base.metadata.create_all)
                last = None
                break
            except Exception as exc:
                last = exc
                await asyncio.sleep(1)
        if last is not None:
            raise last
        async with UnitOfWork() as uow:
            await bootstrap_all(uow)
            await uow.commit()

    asyncio.run(_prepare())
    yield


@pytest.fixture
async def client():
    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


# ---------------------------------------------------------------------------- helpers
@pytest.fixture
async def registered(client: httpx.AsyncClient) -> dict:
    """Register a fresh user + org and return tokens, headers, and the org id."""
    email = f"user-{uuid.uuid4().hex[:10]}@example.com"
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Sup3rSecret!",
            "full_name": "Test User",
            "organization_name": "Test Org",
        },
    )
    assert resp.status_code == 201, resp.text
    tokens = resp.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    me = await client.get("/api/v1/auth/me", headers=headers)
    org_id = me.json()["memberships"][0]["organization_id"]
    return {
        "email": email,
        "access": tokens["access_token"],
        "refresh": tokens["refresh_token"],
        "org_id": org_id,
        "headers": {**headers, "X-Org-Id": org_id},
    }


@pytest.fixture
async def connected_device(client: httpx.AsyncClient, registered: dict, bridge: FakeBridge) -> dict:
    """Create a device and mark it CONNECTED via a bridge connection event."""
    resp = await client.post("/api/v1/devices", json={"name": "Test Phone"}, headers=registered["headers"])
    assert resp.status_code == 201, resp.text
    device_id = resp.json()["id"]

    event = {
        "id": f"evt_{uuid.uuid4().hex}",
        "type": "connection.update",
        "device_id": device_id,
        "data": {"status": "connected", "phone": "14155550000", "wa_jid": "14155550000@s.whatsapp.net"},
    }
    ingest = await client.post(
        "/internal/bridge/events", json=event, headers={"Authorization": f"Bearer {BRIDGE_TOKEN}"}
    )
    assert ingest.status_code == 200, ingest.text
    return {**registered, "device_id": device_id}
