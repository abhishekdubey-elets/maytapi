"""AI employee API: admin settings, WhatsApp account linking, linked identities, conversations, tool catalog."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends

from app.api.deps import OrgContext, UserPrincipal, get_uow, require_any, require_org
from app.channels.whatsapp_cloud.adapter import get_whatsapp_cloud
from app.core.config import settings
from app.core.errors import NotFoundError, PermissionDeniedError, ValidationAppError
from app.db.uow import UnitOfWork
from app.domain.enums import MembershipStatus
from app.domain.permissions import ALL_PERMISSIONS, Permission
from app.models.employee import EmployeeIdentity
from app.schemas.common import Message as Ack
from app.schemas.common import Page
from app.schemas.employee import (
    EmployeeConversationOut,
    EmployeeDecisionIn,
    EmployeeDecisionOut,
    EmployeeDeviceOut,
    EmployeeMessageOut,
    EmployeePlaygroundIn,
    EmployeePlaygroundOut,
    EmployeeSettingsIn,
    EmployeeSettingsOut,
    EmployeeStatusOut,
    EmployeeToolOut,
    IdentityOut,
    InviteOut,
    LinkCodeIn,
    LinkCodeOut,
)
from app.services.agent.util import mask_jid
from app.services.employee.identity import IdentityService
from app.services.employee.inbound import get_or_create_settings
from app.services.employee.playground import EmployeePlayground
from app.services.employee.tools import employee_tools

router = APIRouter(prefix="/employee", tags=["ai-employee"])

_READ = require_any(Permission.AGENT_READ)
_WRITE = require_any(Permission.AGENT_WRITE)


def _identity_out(row: EmployeeIdentity) -> IdentityOut:
    """Phone numbers are always masked in API responses."""
    return IdentityOut(
        id=row.id,
        user_id=row.user_id,
        channel=row.channel,
        number=mask_jid(row.external_id) or "",
        display_name=row.display_name,
        status=row.status,
        linked_at=row.linked_at,
        last_seen_at=row.last_seen_at,
    )


@router.get("/settings", response_model=EmployeeStatusOut)
async def get_settings(ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)) -> EmployeeStatusOut:
    row = await get_or_create_settings(uow, ctx.org_id)
    await uow.commit()
    device = await uow.devices.get_for_org(row.bridge_device_id, ctx.org_id) if row.bridge_device_id else None
    return EmployeeStatusOut(
        settings=EmployeeSettingsOut.model_validate(row),
        channel_configured=get_whatsapp_cloud().configured,
        whatsapp_number=settings.whatsapp_cloud_display_number or None,
        device=EmployeeDeviceOut(id=device.id, name=device.name, phone_number=device.phone_number, status=device.status)
        if device
        else None,
    )


@router.put("/settings", response_model=EmployeeSettingsOut)
async def put_settings(
    body: EmployeeSettingsIn, ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)
) -> EmployeeSettingsOut:
    if body.allowed_tools is not None:
        unknown = sorted(set(body.allowed_tools) - {t.name for t in employee_tools()})
        if unknown:
            raise ValidationAppError(f"Unknown tools: {', '.join(unknown)}", code="unknown_tools")
    if body.bridge_device_id is not None and await uow.devices.get_for_org(body.bridge_device_id, ctx.org_id) is None:
        raise NotFoundError("Device not found in this organization")
    row = await get_or_create_settings(uow, ctx.org_id)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    uow.audit.record(
        action="employee.settings.updated",
        organization_id=ctx.org_id,
        actor_user_id=ctx.actor_user_id,
        target_type="employee_settings",
        target_id=str(ctx.org_id),
        metadata={
            "enabled": body.enabled,
            "approval_policy": body.approval_policy,
            "allowed_tools": body.allowed_tools,
            "bridge_device_id": str(body.bridge_device_id) if body.bridge_device_id else None,
        },
    )
    await uow.commit()
    await uow.session.refresh(row)
    return EmployeeSettingsOut.model_validate(row)


@router.post("/link-codes", response_model=LinkCodeOut)
async def create_link_code(
    body: LinkCodeIn | None = None,
    principal: UserPrincipal = Depends(require_org),
    uow: UnitOfWork = Depends(get_uow),
) -> LinkCodeOut:
    """Invite a WhatsApp number to use the AI employee. Only that number can redeem the code; it then acts as the
    chosen team member with their permissions. Dashboard login only (API keys can't link identities)."""
    principal.require(Permission.AGENT_READ)
    body = body or LinkCodeIn()
    org_id: uuid.UUID = principal.org_id  # type: ignore[assignment]
    target_id = body.user_id or principal.user_id
    if target_id != principal.user_id:
        if Permission.AGENT_WRITE not in _user_permissions(principal):
            raise PermissionDeniedError("Only AI employee admins (agent:write) can add numbers for other members")
        membership = await uow.memberships.get_for_user_org(target_id, org_id)  # type: ignore[arg-type]
        if membership is None or membership.status != MembershipStatus.ACTIVE:
            raise NotFoundError("That person isn't an active member of this organization")
    phone = "".join(ch for ch in (body.phone or "") if ch.isdigit()) or None
    if body.phone is not None and not (phone and 8 <= len(phone) <= 15):
        raise ValidationAppError("Enter the WhatsApp number in international format, e.g. +91 98765 43210")
    code, expires = await IdentityService(uow).create_link_code(
        org_id,
        target_id,  # type: ignore[arg-type]
        phone=phone,
        created_by=principal.user_id,
    )
    await uow.commit()
    target = await uow.users.get(target_id)
    acts_as = (target.full_name or target.email) if target else None
    # The number to message: the org's QR-linked AI employee device, else the Cloud API number - but only a *real*,
    # usable channel. Never fall back to a number that isn't actually wired up.
    row = await uow.employee_settings.get_by_org(org_id)
    device = await uow.devices.get_for_org(row.bridge_device_id, org_id) if row and row.bridge_device_id else None
    if device is not None:
        number = (device.phone_number or "").lstrip("+")
    elif get_whatsapp_cloud().configured:
        number = settings.whatsapp_cloud_display_number.lstrip("+")
    else:
        number = ""
    window = (
        f"{settings.employee_invite_ttl_hours} hours" if phone else f"{settings.employee_link_code_ttl_minutes} minutes"
    )
    sender = f"from +{phone} " if phone else ""
    if number:
        instructions = f"Send “LINK {code}” {sender}to +{number} on WhatsApp within {window}."
    elif device is not None:
        instructions = (
            f"Send “LINK {code}” {sender}to the AI employee device ({device.name}) within {window}. "
            "Its number isn't known yet — reconnect it on the Devices page."
        )
    else:
        instructions = (
            "No WhatsApp channel is set up yet. In Organization settings choose a QR-linked device as "
            f"the AI employee's number (or configure the Cloud API), then send “LINK {code}” {sender}to it "
            f"within {window}."
        )
    if phone:
        instructions += " Only that number can use this code."
    share_text = (
        f"You've been added to our AI employee on WhatsApp. Send this message to +{number}: LINK {code} "
        f"(valid {window})."
        if number
        else None
    )
    return LinkCodeOut(
        code=code,
        expires_at=expires,
        instructions=instructions,
        whatsapp_link=f"https://wa.me/{number}?text={quote(f'LINK {code}')}" if number else None,
        phone=f"+{phone}" if phone else None,
        acts_as=acts_as,
        share_text=share_text,
        share_link=f"https://wa.me/{phone}?text={quote(share_text)}" if phone and share_text else None,
    )


@router.get("/invites", response_model=list[InviteOut])
async def pending_invites(
    principal: UserPrincipal = Depends(require_org), uow: UnitOfWork = Depends(get_uow)
) -> list[InviteOut]:
    """Numbers invited but not linked yet. Admins see the whole org; others their own."""
    principal.require(Permission.AGENT_READ)
    admin = Permission.AGENT_WRITE in _user_permissions(principal)
    rows = await uow.employee_link_codes.pending(
        principal.org_id,  # type: ignore[arg-type]
        user_id=None if admin else principal.user_id,
    )
    out = []
    for r in rows:
        user = await uow.users.get(r.user_id)
        out.append(
            InviteOut(
                id=r.id,
                phone=f"+{r.phone}",
                acts_as=(user.full_name or user.email) if user else "?",
                expires_at=r.expires_at,
                created_at=r.created_at,
            )
        )
    return out


@router.delete("/invites/{invite_id}", response_model=Ack)
async def revoke_invite(
    invite_id: uuid.UUID, principal: UserPrincipal = Depends(require_org), uow: UnitOfWork = Depends(get_uow)
) -> Ack:
    row = await uow.employee_link_codes.get(invite_id)
    if row is None or row.organization_id != principal.org_id or row.used_at is not None:
        raise NotFoundError("Invite not found")
    if row.user_id != principal.user_id and Permission.AGENT_WRITE not in _user_permissions(principal):
        raise PermissionDeniedError("You can only revoke your own invites")
    row.expires_at = datetime.now(UTC)
    uow.audit.record(
        action="employee.invite.revoked",
        organization_id=principal.org_id,
        actor_user_id=principal.user_id,
        target_type="employee_link_code",
        target_id=str(row.id),
    )
    await uow.commit()
    return Ack(message="Invite revoked")


@router.get("/identities/me", response_model=list[IdentityOut])
async def my_identities(
    principal: UserPrincipal = Depends(require_org), uow: UnitOfWork = Depends(get_uow)
) -> list[IdentityOut]:
    rows = await uow.employee_identities.list_for_user(principal.org_id, principal.user_id)  # type: ignore[arg-type]
    return [_identity_out(r) for r in rows]


@router.get("/identities", response_model=list[IdentityOut])
async def org_identities(ctx: OrgContext = Depends(_WRITE), uow: UnitOfWork = Depends(get_uow)) -> list[IdentityOut]:
    return [_identity_out(r) for r in await uow.employee_identities.list_for_org(ctx.org_id)]


@router.delete("/identities/{identity_id}", response_model=Ack)
async def revoke_identity(
    identity_id: uuid.UUID, ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)
) -> Ack:
    row = await uow.employee_identities.get_for_org_or_404(identity_id, ctx.org_id)
    if row.user_id != ctx.actor_user_id and Permission.AGENT_WRITE not in ctx.permissions:
        raise PermissionDeniedError("You can only unlink your own WhatsApp number")
    await IdentityService(uow).revoke(row, actor_user_id=ctx.actor_user_id)
    await uow.commit()
    return Ack(message="WhatsApp number unlinked")


@router.get("/conversations", response_model=Page[EmployeeConversationOut])
async def conversations(
    limit: int = 50, cursor: str | None = None, ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)
) -> Page[EmployeeConversationOut]:
    # Staff chats are private: everyone sees their own; agent admins (agent:write) see the whole org.
    only = None if Permission.AGENT_WRITE in ctx.permissions else ctx.actor_user_id
    if only is None and Permission.AGENT_WRITE not in ctx.permissions:
        return Page(data=[])
    page = await uow.employee_conversations.paginate(ctx.org_id, user_id=only, limit=min(limit, 200), cursor=cursor)
    return Page(
        data=[EmployeeConversationOut.model_validate(c) for c in page.items],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
    )


@router.get("/conversations/{conversation_id}/messages", response_model=list[EmployeeMessageOut])
async def conversation_messages(
    conversation_id: uuid.UUID, ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)
) -> list[EmployeeMessageOut]:
    conv = await uow.employee_conversations.get_for_org(conversation_id, ctx.org_id)
    if conv is None or (conv.user_id != ctx.actor_user_id and Permission.AGENT_WRITE not in ctx.permissions):
        raise NotFoundError("Conversation not found")
    return [EmployeeMessageOut.model_validate(m) for m in await uow.employee_messages.list_for_conversation(conv.id)]


@router.get("/tools", response_model=list[EmployeeToolOut])
async def tools(ctx: OrgContext = Depends(_READ), uow: UnitOfWork = Depends(get_uow)) -> list[EmployeeToolOut]:
    row = await uow.employee_settings.get_by_org(ctx.org_id)
    allow = set(row.allowed_tools) if row and row.allowed_tools is not None else None
    mine = ctx.permissions if ctx.actor_user_id else frozenset(ALL_PERMISSIONS) & ctx.permissions
    return [
        EmployeeToolOut(
            name=t.name,
            description=t.description,
            risk_level=str(t.risk_level),
            required_permissions=sorted(t.required_permissions),
            enabled=allow is None or t.name in allow,
            you_can_use=t.required_permissions <= mine,
        )
        for t in employee_tools()
    ]


# =============================================================================== playground (dashboard chat)
# Dashboard session only (require_org = JWT): the agent acts as *this* person with their role's permissions.


def _user_permissions(principal: UserPrincipal) -> frozenset[str]:
    return frozenset(ALL_PERMISSIONS) if principal.is_superadmin else principal.permissions


@router.get("/playground", response_model=list[EmployeeMessageOut])
async def playground_history(
    principal: UserPrincipal = Depends(require_org), uow: UnitOfWork = Depends(get_uow)
) -> list[EmployeeMessageOut]:
    principal.require(Permission.AGENT_READ)
    rows = await EmployeePlayground(uow).history(principal.user, principal.org_id)  # type: ignore[arg-type]
    return [EmployeeMessageOut.model_validate(r) for r in rows]


@router.post("/playground", response_model=EmployeePlaygroundOut)
async def playground_send(
    body: EmployeePlaygroundIn, principal: UserPrincipal = Depends(require_org), uow: UnitOfWork = Depends(get_uow)
) -> EmployeePlaygroundOut:
    """Talk to the AI employee from the dashboard. Tool calls are REAL and run with your permissions."""
    principal.require(Permission.AGENT_READ)
    out = await EmployeePlayground(uow).send(
        principal.user,
        principal.org_id,
        _user_permissions(principal),
        body.message,  # type: ignore[arg-type]
    )
    return EmployeePlaygroundOut.model_validate(out)


@router.post("/playground/reset", response_model=Ack)
async def playground_reset(principal: UserPrincipal = Depends(require_org), uow: UnitOfWork = Depends(get_uow)) -> Ack:
    await EmployeePlayground(uow).reset(principal.user, principal.org_id)  # type: ignore[arg-type]
    return Ack(message="Started a fresh playground conversation")


@router.post("/approvals/{approval_id}/decide", response_model=EmployeeDecisionOut)
async def decide_own_approval(
    approval_id: uuid.UUID,
    body: EmployeeDecisionIn,
    principal: UserPrincipal = Depends(require_org),
    uow: UnitOfWork = Depends(get_uow),
) -> EmployeeDecisionOut:
    """Approve/reject an AI employee action *you* requested (from the playground or WhatsApp)."""
    out = await EmployeePlayground(uow).decide(
        principal.user,
        principal.org_id,
        approval_id,
        body.decision,  # type: ignore[arg-type]
    )
    return EmployeeDecisionOut.model_validate(out)
