"""Organization, membership, and invitation service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from app.core.config import settings
from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationAppError
from app.core.security import generate_opaque_token, hash_token
from app.db.uow import UnitOfWork
from app.domain.enums import InvitationStatus, MembershipStatus, SystemRole
from app.models.organization import Invitation, Membership, Organization
from app.schemas.organization import MemberPublic, OrganizationUpdate


class OrganizationService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    async def get(self, org_id: uuid.UUID) -> Organization:
        org = await self.uow.organizations.get(org_id)
        if org is None:
            raise NotFoundError("Organization not found")
        return org

    async def create_organization(self, *, owner_user_id: uuid.UUID, name: str) -> Organization:
        """Create a new org for an existing user, making them its owner with a trial subscription."""
        from app.core.utils import unique_slug
        from app.domain.enums import SubscriptionStatus
        from app.models.billing import Subscription

        owner_role = await self.uow.roles.get_system_role(SystemRole.OWNER.value)
        free_plan = await self.uow.plans.get_by_code("free")
        if owner_role is None or free_plan is None:
            raise ValidationAppError("Platform is not bootstrapped", code="not_bootstrapped")

        org = Organization(name=name.strip(), slug=unique_slug(name))
        self.uow.organizations.add(org)
        await self.uow.flush()
        self.uow.memberships.add(
            Membership(
                organization_id=org.id,
                user_id=owner_user_id,
                role_id=owner_role.id,
                status=MembershipStatus.ACTIVE,
            )
        )
        now = datetime.now(UTC)
        self.uow.subscriptions.add(
            Subscription(
                organization_id=org.id,
                plan_id=free_plan.id,
                status=SubscriptionStatus.TRIALING,
                trial_end=now + timedelta(days=14),
                current_period_start=now,
                current_period_end=now + timedelta(days=30),
            )
        )
        self.uow.audit.record(
            action="org.create",
            organization_id=org.id,
            actor_user_id=owner_user_id,
            target_type="organization",
            target_id=str(org.id),
        )
        await self.uow.flush()
        return org

    async def update(self, org: Organization, data: OrganizationUpdate) -> Organization:
        if data.name is not None:
            org.name = data.name
        if data.billing_email is not None:
            org.billing_email = str(data.billing_email)
        if data.settings is not None:
            org.settings = {**org.settings, **data.settings}
        self.uow.audit.record(
            action="org.update", organization_id=org.id, target_type="organization", target_id=str(org.id)
        )
        return org

    async def list_members(self, org_id: uuid.UUID) -> list[MemberPublic]:
        memberships = await self.uow.memberships.list_for_org(org_id)
        return [
            MemberPublic(
                user_id=m.user_id,
                email=m.user.email,
                full_name=m.user.full_name,
                role=m.role.name,
                status=m.status,
                joined_at=m.created_at,
            )
            for m in memberships
        ]

    async def invite(
        self, *, organization_id: uuid.UUID, actor_user_id: uuid.UUID, email: str, role_name: str
    ) -> tuple[Invitation, str]:
        # Enforce team-size plan limit.
        sub = await self.uow.subscriptions.get_for_org(organization_id)
        members = await self.uow.memberships.list_for_org(organization_id)
        if sub is not None and len([m for m in members if m.status == MembershipStatus.ACTIVE]) >= sub.plan.max_team:
            raise ConflictError(f"Team size limit reached ({sub.plan.max_team})", code="team_limit")

        role = await self._resolve_role(organization_id, role_name)
        raw_token = generate_opaque_token()
        invitation = Invitation(
            organization_id=organization_id,
            role_id=role.id,
            invited_by=actor_user_id,
            email=email.strip().lower(),
            token_hash=hash_token(raw_token),
            status=InvitationStatus.PENDING,
            expires_at=datetime.now(UTC) + timedelta(seconds=settings.invitation_ttl_seconds),
        )
        self.uow.invitations.add(invitation)
        self.uow.notifications.enqueue(
            template="team_invitation", organization_id=organization_id, context={"email": email, "token": raw_token}
        )
        self.uow.audit.record(
            action="member.invite",
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            target_type="invitation",
            metadata={"email": email, "role": role_name},
        )
        await self.uow.flush()
        return invitation, raw_token

    async def accept_invitation(self, *, raw_token: str, user_id: uuid.UUID) -> Membership:
        invitation = await self.uow.invitations.get_by_token(raw_token)
        if invitation is None or invitation.status != InvitationStatus.PENDING:
            raise NotFoundError("Invitation not found or already used")
        if invitation.expires_at < datetime.now(UTC):
            invitation.status = InvitationStatus.EXPIRED
            raise ValidationAppError("Invitation has expired", code="invitation_expired")

        existing = await self.uow.memberships.get_for_user_org(user_id, invitation.organization_id)
        if existing is not None:
            invitation.status = InvitationStatus.ACCEPTED
            return existing

        membership = Membership(
            organization_id=invitation.organization_id,
            user_id=user_id,
            role_id=invitation.role_id,
            status=MembershipStatus.ACTIVE,
        )
        self.uow.memberships.add(membership)
        invitation.status = InvitationStatus.ACCEPTED
        self.uow.audit.record(
            action="member.join",
            organization_id=invitation.organization_id,
            actor_user_id=user_id,
            target_type="membership",
        )
        await self.uow.flush()
        return membership

    async def change_member_role(
        self, *, organization_id: uuid.UUID, target_user_id: uuid.UUID, role_name: str
    ) -> Membership:
        membership = await self.uow.memberships.get_for_user_org(target_user_id, organization_id)
        if membership is None:
            raise NotFoundError("Member not found")
        if membership.role.name == SystemRole.OWNER.value and role_name != SystemRole.OWNER.value:
            await self._guard_last_owner(organization_id, target_user_id)
        role = await self._resolve_role(organization_id, role_name)
        membership.role_id = role.id
        self.uow.audit.record(
            action="member.role_change",
            organization_id=organization_id,
            target_type="membership",
            metadata={"user_id": str(target_user_id), "role": role_name},
        )
        return membership

    async def remove_member(self, *, organization_id: uuid.UUID, target_user_id: uuid.UUID) -> None:
        membership = await self.uow.memberships.get_for_user_org(target_user_id, organization_id)
        if membership is None:
            raise NotFoundError("Member not found")
        if membership.role.name == SystemRole.OWNER.value:
            await self._guard_last_owner(organization_id, target_user_id)
        membership.status = MembershipStatus.REVOKED
        self.uow.audit.record(
            action="member.remove",
            organization_id=organization_id,
            target_type="membership",
            metadata={"user_id": str(target_user_id)},
        )

    async def list_roles(self, organization_id: uuid.UUID):
        return await self.uow.roles.list_for_org(organization_id)

    # ------------------------------------------------------------------ internals
    async def _resolve_role(self, organization_id: uuid.UUID, role_name: str):
        role = await self.uow.roles.get_system_role(role_name)
        if role is None:
            for r in await self.uow.roles.list_for_org(organization_id):
                if r.name == role_name:
                    return r
            raise ValidationAppError(f"Unknown role: {role_name}", code="role_invalid")
        return role

    async def _guard_last_owner(self, organization_id: uuid.UUID, excluding_user: uuid.UUID) -> None:
        members = await self.uow.memberships.list_for_org(organization_id)
        owners = [
            m
            for m in members
            if m.role.name == SystemRole.OWNER.value
            and m.status == MembershipStatus.ACTIVE
            and m.user_id != excluding_user
        ]
        if not owners:
            raise PermissionDeniedError("Cannot remove or demote the last owner", code="last_owner")
