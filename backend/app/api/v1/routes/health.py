"""Liveness, readiness, and version endpoints."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from app import __version__
from app.core.config import settings
from app.db.session import get_engine
from app.infra import redis as redis_infra

router = APIRouter(tags=["system"])


@router.get("/health", summary="Liveness probe")
async def health() -> dict:
    return {"status": "ok", "service": "openmaytapi-backend", "version": __version__}


@router.get("/health/ready", summary="Readiness probe")
async def ready() -> dict:
    checks: dict[str, str] = {}

    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["database"] = f"error: {type(exc).__name__}"

    checks["redis"] = "ok" if await redis_infra.ping() else "error"

    all_ok = all(v == "ok" for v in checks.values())
    return {"status": "ready" if all_ok else "degraded", "checks": checks}


@router.get("/version", summary="Build/version info")
async def version() -> dict:
    return {"version": __version__, "environment": settings.env}
