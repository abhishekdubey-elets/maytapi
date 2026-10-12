"""Identity resolution and account linking for the AI employee.

    WhatsApp number (from a Meta-signed webhook)
        -> employee_identity (created only by the user's own link flow)
        -> user (active)  -> membership in the linked org (active)  -> role permission codes

The agent then acts with exactly those permission codes - the same codes the REST routes require. There is
no service account and no phone-number -> data shortcut.

Linking: a logged-in user generates a one-time code in the dashboard (HMAC-hashed at rest, 10 min, single
use) and sends ``LINK <code>`` from their WhatsApp. That proves control of both the account and the number.
Passwords are never requested over WhatsApp. Redemption attempts are rate-limited per number.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from app.core.config import settings
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.domain.enums import EmployeeIdentityStatus, MembershipStatus, OrgStatus, UserStatus
from app.domain.permissions import ALL_PERMISSIONS
from app.infra.redis import rate_limit
from app.models.employee import EmployeeIdentity, EmployeeLinkCode
from app.models.organization import Organization
from app.models.user import User
from app.services.agent.util import mask_jid

logger = get_logger("employee.identity")

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I
_LINK_RE = re.compile(r"^\s*/?link\s+([A-Za-z0-9][A-Za-z0-9\- ]{6,14})\s*$", re.I)

UNLINKED_REPLY = (
    "I don't recognize this WhatsApp number, so I can't help here. If you're part of the team, ask an admin to "
    "add your number in OpenMaytapi (*AI Employee → Who can use the AI employee*), then send me the invite code "
    "(e.g. *LINK ABCD-2345*)."
)


class ResolutionProblem(StrEnum):
    UNLINKED = "unlinked"
    USER_INACTIVE = "user_inactive"
    NO_MEMBERSHIP = "no_membership"
    ORG_INACTIVE = "org_inactive"


@dataclass
class EmployeePrincipal:
    user: User
    organization: Organization
    identity: EmployeeIdentity | None  # None for the dashboard playground (authenticated by the user's JWT)
    permissions: frozenset[str]
    is_superadmin: bool

    @property
    def org_id(self) -> uuid.UUID:
        return self.organization.id

    def can(self, *codes: str) -> bool:
        return all(code in self.permissions for code in codes)


@dataclass
class Resolution:
    principal: EmployeePrincipal | None = None
    problem: ResolutionProblem | None = None

    @property
    def message(self) -> str:
        return {
            ResolutionProblem.UNLINKED: UNLINKED_REPLY,
            ResolutionProblem.USER_INACTIVE: "Your OpenMaytapi account is disabled, so I can't help from here.",
            ResolutionProblem.NO_MEMBERSHIP: (
                "Your access to the linked organization is no longer active. Ask an admin, then link again."
            ),
            ResolutionProblem.ORG_INACTIVE: "The linked organization is not active.",
        }.get(self.problem, "")  # type: ignore[arg-type]


def normalize_code(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", raw).upper()


def hash_code(code: str) -> str:
    """HMAC (keyed with the app secret) so a database leak alone doesn't reveal or enable guessing codes."""
    return hmac.new(settings.secret_key.encode(), normalize_code(code).encode(), hashlib.sha256).hexdigest()


def parse_link_command(text: str) -> str | None:
    m = _LINK_RE.match(text or "")
    return normalize_code(m.group(1)) if m else None


class IdentityService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    async def resolve(self, channel: str, external_id: str) -> Resolution:
        identity = await self.uow.employee_identities.get_active(channel, external_id)
        if identity is None:
            return Resolution(problem=ResolutionProblem.UNLINKED)
        user = await self.uow.users.get_with_memberships(identity.user_id)
        if user is None or user.status != UserStatus.ACTIVE:
            return Resolution(problem=ResolutionProblem.USER_INACTIVE)
        membership = await self.uow.memberships.get_for_user_org(user.id, identity.organization_id)
        if membership is None or membership.status != MembershipStatus.ACTIVE:
            return Resolution(problem=ResolutionProblem.NO_MEMBERSHIP)
        org = await self.uow.organizations.get(identity.organization_id)
        if org is None or org.status != OrgStatus.ACTIVE:
            return Resolution(problem=ResolutionProblem.ORG_INACTIVE)
        # Same rule as api/deps.get_org_context: superadmins hold every permission in orgs they belong to.
        permissions = frozenset(ALL_PERMISSIONS) if user.is_superadmin else frozenset(membership.role.permission_codes)
        identity.last_seen_at = datetime.now(UTC)
        return Resolution(
            principal=EmployeePrincipal(
                user=user,
                organization=org,
                identity=identity,
                permissions=permissions,
                is_superadmin=user.is_superadmin,
            )
        )

    # ------------------------------------------------------------------ linking
    async def create_link_code(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        phone: str | None = None,
        created_by: uuid.UUID | None = None,
    ) -> tuple[str, datetime]:
        """One-time code. With ``phone`` it's an invite only that WhatsApp number can redeem (24 h by default)."""
        raw = "".join(secrets.choice(_ALPHABET) for _ in range(8))
        ttl = (
            timedelta(hours=settings.employee_invite_ttl_hours)
            if phone
            else timedelta(minutes=settings.employee_link_code_ttl_minutes)
        )
        expires = datetime.now(UTC) + ttl
        self.uow.employee_link_codes.add(
            EmployeeLinkCode(
                organization_id=org_id,
                user_id=user_id,
                code_hash=hash_code(raw),
                expires_at=expires,
                phone=phone,
                created_by=created_by or user_id,
            )
        )
        self.uow.audit.record(
            action="employee.invite.created" if phone else "employee.link_code.created",
            organization_id=org_id,
            actor_user_id=created_by or user_id,
            target_type="user",
            target_id=str(user_id),
            metadata={"phone": mask_jid(phone)} if phone else None,
        )
        await self.uow.flush()
        return f"{raw[:4]}-{raw[4:]}", expires

    async def redeem(
        self,
        channel: str,
        external_id: str,
        code: str,
        display_name: str | None,
        *,
        required_org_id: uuid.UUID | None = None,
        sender_phone: str | None = None,
    ) -> tuple[bool, str]:
        """Redeem a link code. ``required_org_id`` pins QR-device links to the device's own organization."""
        try:
            allowed, _, _ = await rate_limit(
                f"employee:link:{channel}:{external_id}", settings.employee_link_attempts_per_hour, 3600
            )
        except Exception:
            allowed = True
        if not allowed:
            return False, "Too many linking attempts. Please wait an hour and generate a new code."
        now = datetime.now(UTC)
        link = await self.uow.employee_link_codes.get_by_hash(hash_code(code))
        if link is None or link.used_at is not None or link.expires_at < now:
            logger.info("employee_link_rejected", sender=mask_jid(external_id))
            return False, "That code is invalid or has expired. Generate a new one in OpenMaytapi and try again."
        if required_org_id is not None and link.organization_id != required_org_id:
            return False, "That code belongs to a different organization. Generate one in the right organization."
        if link.phone and not _same_number(link.phone, sender_phone):
            # Not consumed: the invited person can still use it from the right phone.
            logger.info("employee_link_wrong_number", sender=mask_jid(external_id))
            return False, "This code was issued for a different WhatsApp number, so it can't be used from this one."
        membership = await self.uow.memberships.get_for_user_org(link.user_id, link.organization_id)
        if membership is None or membership.status != MembershipStatus.ACTIVE:
            return False, "That account no longer has access to the organization."

        link.used_at, link.used_by_external_id = now, external_id
        identity = await self.uow.employee_identities.get_any(channel, external_id)
        if (
            identity is not None
            and identity.status == EmployeeIdentityStatus.ACTIVE
            and (identity.user_id != link.user_id or identity.organization_id != link.organization_id)
        ):
            self.uow.audit.record(
                action="employee.identity.relinked",
                organization_id=identity.organization_id,
                actor_user_id=link.user_id,
                target_type="employee_identity",
                target_id=str(identity.id),
            )
        if identity is None:
            identity = EmployeeIdentity(
                channel=channel,
                external_id=external_id,
                organization_id=link.organization_id,
                user_id=link.user_id,
                linked_at=now,
            )
            self.uow.employee_identities.add(identity)
        identity.organization_id, identity.user_id = link.organization_id, link.user_id
        identity.status, identity.linked_at, identity.revoked_at = EmployeeIdentityStatus.ACTIVE, now, None
        identity.display_name = display_name
        await self.uow.flush()
        self.uow.audit.record(
            action="employee.identity.linked",
            organization_id=link.organization_id,
            actor_user_id=link.user_id,
            target_type="employee_identity",
            target_id=str(identity.id),
            metadata={"channel": channel, "number": mask_jid(external_id)},
        )
        org = await self.uow.organizations.get(link.organization_id)
        return True, (
            f"✅ Linked! This WhatsApp number now acts as you in *{org.name if org else 'your organization'}*, "
            "with your existing permissions. Say *hi* or send /help to see what I can do."
        )

    async def revoke(self, identity: EmployeeIdentity, *, actor_user_id: uuid.UUID | None) -> None:
        identity.status, identity.revoked_at = EmployeeIdentityStatus.REVOKED, datetime.now(UTC)
        self.uow.audit.record(
            action="employee.identity.revoked",
            organization_id=identity.organization_id,
            actor_user_id=actor_user_id,
            target_type="employee_identity",
            target_id=str(identity.id),
        )


def _same_number(expected: str, actual: str | None) -> bool:
    a = "".join(ch for ch in expected if ch.isdigit())
    b = "".join(ch for ch in (actual or "") if ch.isdigit())
    return bool(a and b) and (a == b or (a[-10:] == b[-10:] and min(len(a), len(b)) >= 10))
