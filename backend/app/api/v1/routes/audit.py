"""Audit log routes — the immutable trail of state-changing actions for an organization."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query

from app.api.deps import UserPrincipal, get_uow, require_permission
from app.db.uow import UnitOfWork
from app.domain.permissions import Permission
from app.schemas.audit import AuditLogPublic
from app.schemas.common import Page

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("", response_model=Page[AuditLogPublic])
async def list_audit_logs(
    principal: UserPrincipal = Depends(require_permission(Permission.AUDIT_READ)),
    uow: UnitOfWork = Depends(get_uow),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
    action: str | None = Query(default=None, description="Substring match on the action code"),
    actor_user_id: uuid.UUID | None = None,
) -> Page[AuditLogPublic]:
    result = await uow.audit.paginate(
        principal.org_id,  # type: ignore[arg-type]
        limit=limit,
        cursor=cursor,
        action=action,
        actor_user_id=actor_user_id,
    )
    return Page(
        data=[AuditLogPublic.model_validate(a) for a in result.items],
        next_cursor=result.next_cursor,
        has_more=result.has_more,
    )
