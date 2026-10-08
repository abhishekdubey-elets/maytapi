"""Aggregate router for API v1.

Health is mounted at the app root by ``main.py`` (so ``/health`` is probeable without the v1 prefix); the
internal bridge router is also mounted at root. Everything else lives under ``/api/v1``.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.routes import (
    admin,
    agent,
    analytics,
    api_keys,
    audit,
    auth,
    billing,
    bulk,
    devices,
    employee,
    media,
    messages,
    organizations,
    webhooks,
    ws,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(organizations.router)
api_router.include_router(organizations.invitations_router)
api_router.include_router(api_keys.router)
api_router.include_router(devices.router)
api_router.include_router(messages.router)
api_router.include_router(media.router)
api_router.include_router(webhooks.router)
api_router.include_router(bulk.router)
api_router.include_router(analytics.router)
api_router.include_router(analytics.usage_router)
api_router.include_router(billing.router)
api_router.include_router(audit.router)
api_router.include_router(admin.router)
api_router.include_router(ws.router)
api_router.include_router(agent.router)
api_router.include_router(employee.router)
