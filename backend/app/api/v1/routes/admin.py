"""Superadmin platform-management routes."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.deps import get_uow, require_superadmin
from app.db.uow import UnitOfWork
from app.domain.enums import DeviceStatus, UsageMetric, UserStatus
from app.infra import redis as redis_infra
from app.models.device import Device
from app.models.organization import Organization
from app.models.user import User
from app.schemas.common import Message as Ack
from app.services.auth_service import AuthService
from app.services.device_service import DeviceService

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_superadmin)])


@router.get("/orgs")
async def list_orgs(uow: UnitOfWork = Depends(get_uow), limit: int = Query(100, le=500)) -> list[dict]:
    rows = (await uow.session.execute(select(Organization).limit(limit))).scalars().all()
    return [
        {"id": str(o.id), "name": o.name, "slug": o.slug, "status": o.status, "created_at": o.created_at} for o in rows
    ]


@router.get("/users")
async def list_users(uow: UnitOfWork = Depends(get_uow), limit: int = Query(100, le=500)) -> list[dict]:
    rows = (await uow.session.execute(select(User).limit(limit))).scalars().all()
    return [
        {
            "id": str(u.id),
            "email": u.email,
            "status": u.status,
            "is_superadmin": u.is_superadmin,
            "created_at": u.created_at,
        }
        for u in rows
    ]


@router.post("/users/{user_id}/disable", response_model=Ack)
async def disable_user(user_id: uuid.UUID, uow: UnitOfWork = Depends(get_uow)) -> Ack:
    user = await uow.users.get(user_id)
    if user is None:
        from app.core.errors import NotFoundError

        raise NotFoundError("User not found")
    user.status = UserStatus.DISABLED
    await AuthService(uow).revoke_all_sessions(user.id)
    uow.audit.record(action="admin.user_disable", target_type="user", target_id=str(user.id))
    await uow.commit()
    return Ack(message="User disabled")


@router.post("/users/{user_id}/enable", response_model=Ack)
async def enable_user(user_id: uuid.UUID, uow: UnitOfWork = Depends(get_uow)) -> Ack:
    user = await uow.users.get(user_id)
    if user is None:
        from app.core.errors import NotFoundError

        raise NotFoundError("User not found")
    user.status = UserStatus.ACTIVE
    uow.audit.record(action="admin.user_enable", target_type="user", target_id=str(user.id))
    await uow.commit()
    return Ack(message="User enabled")


@router.get("/devices")
async def list_devices(uow: UnitOfWork = Depends(get_uow), limit: int = Query(200, le=1000)) -> list[dict]:
    rows = (await uow.session.execute(select(Device).where(Device.deleted_at.is_(None)).limit(limit))).scalars().all()
    return [
        {
            "id": str(d.id),
            "organization_id": str(d.organization_id),
            "name": d.name,
            "status": d.status,
            "phone": d.phone_number,
            "last_seen_at": d.last_seen_at,
        }
        for d in rows
    ]


@router.post("/devices/{device_id}/force-logout", response_model=Ack)
async def force_logout(device_id: uuid.UUID, uow: UnitOfWork = Depends(get_uow)) -> Ack:
    device = await uow.devices.get(device_id)
    if device is None:
        from app.core.errors import NotFoundError

        raise NotFoundError("Device not found")
    await DeviceService(uow).logout(device)
    uow.audit.record(action="admin.force_logout", target_type="device", target_id=str(device.id))
    await uow.commit()
    return Ack(message="Device logged out")


@router.get("/analytics")
async def global_analytics(uow: UnitOfWork = Depends(get_uow)) -> dict:
    s = uow.session
    orgs = (await s.execute(select(func.count()).select_from(Organization))).scalar_one()
    users = (await s.execute(select(func.count()).select_from(User))).scalar_one()
    devices = (await s.execute(select(func.count()).select_from(Device))).scalar_one()
    connected = (
        await s.execute(select(func.count()).select_from(Device).where(Device.status == DeviceStatus.CONNECTED))
    ).scalar_one()
    from app.models.usage import UsageRecord

    today = date.today()
    sent = (
        await s.execute(
            select(func.coalesce(func.sum(UsageRecord.value), 0)).where(
                UsageRecord.day == today, UsageRecord.metric == UsageMetric.MESSAGES_SENT
            )
        )
    ).scalar_one()
    return {
        "organizations": orgs,
        "users": users,
        "devices": devices,
        "connected_devices": connected,
        "messages_sent_today": int(sent),
    }


@router.get("/health")
async def platform_health(uow: UnitOfWork = Depends(get_uow)) -> dict:
    from sqlalchemy import text

    checks = {}
    try:
        await uow.session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {type(exc).__name__}"
    checks["redis"] = "ok" if await redis_infra.ping() else "error"
    try:
        from app.infra.bridge import get_bridge_client

        await get_bridge_client().health()
        checks["bridge"] = "ok"
    except Exception:
        checks["bridge"] = "unreachable"
    return {"status": "ok" if all(v == "ok" for v in checks.values()) else "degraded", "checks": checks}
