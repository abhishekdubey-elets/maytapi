"""Organization, team, invitation, and role routes (dashboard JWT).

Account-management endpoints operate on the caller's *active* organization (resolved from the ``X-Org-Id``
header or the token's org claim) exposed at ``/orgs/current``.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status

from app.api.deps import UserPrincipal, get_current_user, get_uow, require_permission
from app.db.uow import UnitOfWork
from app.domain.enums import MembershipStatus
from app.domain.permissions import Permission
from app.schemas.common import Message as Ack
from app.schemas.organization import (
    InvitationCreate,
    InvitationPublic,
    MemberPublic,
    MemberUpdate,
    OrganizationCreate,
    OrganizationPublic,
    OrganizationUpdate,
    RolePublic,
)
from app.services.organization_service import OrganizationService

router = APIRouter(prefix="/orgs", tags=["organizations"])
invitations_router = APIRouter(prefix="/invitations", tags=["organizations"])


@router.get("", response_model=list[OrganizationPublic])
async def list_my_orgs(
    principal: UserPrincipal = Depends(get_current_user), uow: UnitOfWork = Depends(get_uow)
) -> list[OrganizationPublic]:
    memberships = await uow.memberships.list_for_user(principal.user_id)
    return [
        OrganizationPublic.model_validate(m.organization) for m in memberships if m.status == MembershipStatus.ACTIVE
    ]


@router.post("", response_model=OrganizationPublic, status_code=status.HTTP_201_CREATED)
async def create_org(
    body: OrganizationCreate,
    principal: UserPrincipal = Depends(get_current_user),
    uow: UnitOfWork = Depends(get_uow),
) -> OrganizationPublic:
    org = await OrganizationService(uow).create_organization(owner_user_id=principal.user_id, name=body.name)
    await uow.commit()
    return OrganizationPublic.model_validate(org)


@router.get("/current", response_model=OrganizationPublic)
async def get_current_org(
    principal: UserPrincipal = Depends(require_permission(Permission.ORG_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> OrganizationPublic:
    org = await OrganizationService(uow).get(principal.org_id)  # type: ignore[arg-type]
    return OrganizationPublic.model_validate(org)


@router.patch("/current", response_model=OrganizationPublic)
async def update_current_org(
    body: OrganizationUpdate,
    principal: UserPrincipal = Depends(require_permission(Permission.ORG_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> OrganizationPublic:
    service = OrganizationService(uow)
    org = await service.get(principal.org_id)  # type: ignore[arg-type]
    await service.update(org, body)
    await uow.commit()
    return OrganizationPublic.model_validate(org)


@router.get("/current/members", response_model=list[MemberPublic])
async def list_members(
    principal: UserPrincipal = Depends(require_permission(Permission.MEMBERS_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> list[MemberPublic]:
    return await OrganizationService(uow).list_members(principal.org_id)  # type: ignore[arg-type]


@router.post("/current/invitations", response_model=InvitationPublic, status_code=status.HTTP_201_CREATED)
async def invite_member(
    body: InvitationCreate,
    principal: UserPrincipal = Depends(require_permission(Permission.MEMBERS_INVITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> InvitationPublic:
    invitation, _token = await OrganizationService(uow).invite(
        organization_id=principal.org_id,
        actor_user_id=principal.user_id,  # type: ignore[arg-type]
        email=body.email,
        role_name=body.role,
    )
    await uow.commit()
    return InvitationPublic.model_validate(invitation)


@router.patch("/current/members/{user_id}", response_model=Ack)
async def update_member(
    user_id: uuid.UUID,
    body: MemberUpdate,
    principal: UserPrincipal = Depends(require_permission(Permission.MEMBERS_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> Ack:
    await OrganizationService(uow).change_member_role(
        organization_id=principal.org_id,
        target_user_id=user_id,
        role_name=body.role,  # type: ignore[arg-type]
    )
    await uow.commit()
    return Ack(message="Member updated")


@router.delete("/current/members/{user_id}", response_model=Ack)
async def remove_member(
    user_id: uuid.UUID,
    principal: UserPrincipal = Depends(require_permission(Permission.MEMBERS_WRITE)),
    uow: UnitOfWork = Depends(get_uow),
) -> Ack:
    await OrganizationService(uow).remove_member(
        organization_id=principal.org_id,
        target_user_id=user_id,  # type: ignore[arg-type]
    )
    await uow.commit()
    return Ack(message="Member removed")


@router.get("/current/roles", response_model=list[RolePublic])
async def list_roles(
    principal: UserPrincipal = Depends(require_permission(Permission.ROLES_READ)),
    uow: UnitOfWork = Depends(get_uow),
) -> list[RolePublic]:
    roles = await OrganizationService(uow).list_roles(principal.org_id)  # type: ignore[arg-type]
    return [
        RolePublic(id=r.id, name=r.name, is_system=r.is_system, permissions=sorted(r.permission_codes)) for r in roles
    ]


@invitations_router.post("/{token}/accept", response_model=Ack)
async def accept_invitation(
    token: str,
    principal: UserPrincipal = Depends(get_current_user),
    uow: UnitOfWork = Depends(get_uow),
) -> Ack:
    await OrganizationService(uow).accept_invitation(raw_token=token, user_id=principal.user_id)
    await uow.commit()
    return Ack(message="Invitation accepted")
