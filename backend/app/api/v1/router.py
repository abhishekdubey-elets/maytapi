"""Aggregate router for API v1.

Routers are added here as each module lands. Health is mounted at the app root (not under the v1 prefix)
by ``main.py`` so orchestrators can probe ``/health`` directly.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.routes import auth

api_router = APIRouter()
api_router.include_router(auth.router)

# Routers added in subsequent phases (kept here as the wiring map):
#   from app.api.v1.routes import organizations, api_keys, devices, messages, media, webhooks, \
#       bulk, analytics, usage, billing, admin
#   api_router.include_router(organizations.router)
#   api_router.include_router(api_keys.router)
#   api_router.include_router(devices.router)
#   api_router.include_router(messages.router)
#   api_router.include_router(media.router)
#   api_router.include_router(webhooks.router)
#   api_router.include_router(bulk.router)
#   api_router.include_router(analytics.router)
#   api_router.include_router(usage.router)
#   api_router.include_router(billing.router)
#   api_router.include_router(admin.router)
