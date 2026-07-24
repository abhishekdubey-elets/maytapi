"""Authentication & account service.

Owns the full auth lifecycle: registration (user + org + owner membership + trial subscription), login with
optional 2FA, rotating refresh tokens, logout/revocation, email verification, password reset, and TOTP
enrolment. All state changes go through the Unit of Work; the caller commits.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta


from app.core.config import settings
from app.core.errors import AuthenticationError, ConflictError, NotFoundError, ValidationAppError
from app.core.security import (
    create_access_token,
    create_purpose_token,
    create_refresh_token_jwt,
    decode_purpose_token,
    decrypt_str,
    encrypt_str,
    generate_recovery_codes,
    generate_totp_secret,
    hash_password,
    hash_token,
    needs_rehash,
    totp_provisioning_uri,
    verify_password,
    verify_totp,
)
from app.core.utils import unique_slug
from app.db.uow import UnitOfWork
from app.domain.enums import (
    MembershipStatus,
    SubscriptionStatus,
    SystemRole,
    UserStatus,
)
from app.models.billing import Subscription
from app.models.organization import Membership, Organization
from app.models.user import MfaCredential, RefreshToken, User
from app.schemas.auth import (
    MembershipPublic,
    MeResponse,
    MfaChallenge,
    MfaSetupResponse,
    TokenPair,
    UserPublic,
)

TRIAL_DAYS = 14


class AuthService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    # ------------------------------------------------------------------ registration
    async def register(
        self,
        *,
        email: str,
        password: str,
        full_name: str,
        organization_name: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> tuple[TokenPair, str]:
        """Create a user + their first organization. Returns tokens and an email-verification token."""
        email = email.strip().lower()
        if await self.uow.users.email_exists(email):
            raise ConflictError("An account with this email already exists", code="email_taken")

        owner_role = await self.uow.roles.get_system_role(SystemRole.OWNER.value)
        free_plan = await self.uow.plans.get_by_code("free")
        if owner_role is None or free_plan is None:
            raise ValidationAppError("Platform is not bootstrapped (run `make seed`)", code="not_bootstrapped")

        user = User(
            email=email,
            password_hash=hash_password(password),
            full_name=full_name.strip(),
            is_email_verified=False,
            status=UserStatus.ACTIVE,
        )
        self.uow.users.add(user)

        org = Organization(name=organization_name.strip(), slug=unique_slug(organization_name))
        self.uow.organizations.add(org)
        await self.uow.flush()  # assign ids

        self.uow.memberships.add(
            Membership(
                organization_id=org.id,
                user_id=user.id,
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
                trial_end=now + timedelta(days=TRIAL_DAYS),
                current_period_start=now,
                current_period_end=now + timedelta(days=30),
            )
        )
        self.uow.audit.record(
            action="user.register",
            organization_id=org.id,
            actor_user_id=user.id,
            target_type="user",
            target_id=str(user.id),
            ip=ip,
            user_agent=user_agent,
        )
        await self.uow.flush()

        tokens = await self._issue_token_pair(user, org_id=org.id, ip=ip, user_agent=user_agent)
        verify_token = create_purpose_token(str(user.id), "email_verify", ttl_seconds=settings.email_verify_ttl_seconds)
        self.uow.notifications.enqueue(
            template="verify_email",
            organization_id=org.id,
            user_id=user.id,
            context={"email": user.email, "token": verify_token},
        )
        return tokens, verify_token

    # ------------------------------------------------------------------ login
    async def authenticate(
        self, *, email: str, password: str, ip: str | None = None, user_agent: str | None = None
    ) -> TokenPair | MfaChallenge:
        user = await self.uow.users.get_by_email(email.strip().lower())
        # Uniform failure to avoid user enumeration / timing leaks.
        if user is None or not user.password_hash or not verify_password(password, user.password_hash):
            raise AuthenticationError("Invalid email or password", code="invalid_credentials")
        if user.status != UserStatus.ACTIVE:
            raise AuthenticationError("Account is disabled", code="account_disabled")

        if needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)

        active_mfa = await self.uow.mfa.get_active_for_user(user.id)
        if active_mfa is not None:
            challenge = create_purpose_token(str(user.id), "mfa", ttl_seconds=300)
            return MfaChallenge(mfa_token=challenge)

        user.last_login_at = datetime.now(UTC)
        self.uow.audit.record(
            action="user.login",
            actor_user_id=user.id,
            target_type="user",
            target_id=str(user.id),
            ip=ip,
            user_agent=user_agent,
        )
        return await self._issue_token_pair(user, ip=ip, user_agent=user_agent)

    async def verify_mfa(
        self, *, mfa_token: str, code: str, ip: str | None = None, user_agent: str | None = None
    ) -> TokenPair:
        try:
            payload = decode_purpose_token(mfa_token, "mfa")
        except Exception as exc:
            raise AuthenticationError("Invalid or expired MFA token", code="mfa_token_invalid") from exc

        user = await self.uow.users.get(uuid.UUID(payload["sub"]))
        if user is None:
            raise AuthenticationError("Invalid MFA token", code="mfa_token_invalid")
        cred = await self.uow.mfa.get_active_for_user(user.id)
        if cred is None:
            raise AuthenticationError("MFA is not enabled", code="mfa_not_enabled")

        if not self._verify_mfa_code(cred, code):
            raise AuthenticationError("Invalid MFA code", code="mfa_code_invalid")

        user.last_login_at = datetime.now(UTC)
        self.uow.audit.record(action="user.login.mfa", actor_user_id=user.id, ip=ip, user_agent=user_agent)
        return await self._issue_token_pair(user, ip=ip, user_agent=user_agent)

    # ------------------------------------------------------------------ refresh / logout
    async def refresh(self, *, raw_refresh: str, ip: str | None = None, user_agent: str | None = None) -> TokenPair:
        stored = await self.uow.refresh_tokens.get_by_token(raw_refresh)
        if stored is None or not stored.is_active:
            raise AuthenticationError("Invalid or expired refresh token", code="refresh_invalid")

        user = await self.uow.users.get(stored.user_id)
        if user is None or user.status != UserStatus.ACTIVE:
            raise AuthenticationError("Account unavailable", code="account_disabled")

        # Rotate: revoke the presented token, issue a fresh pair.
        stored.revoked_at = datetime.now(UTC)
        org_id = self._org_from_access(user)
        return await self._issue_token_pair(
            user, org_id=org_id, ip=ip, user_agent=user_agent, device_label=stored.device_label
        )

    async def logout(self, *, raw_refresh: str) -> None:
        stored = await self.uow.refresh_tokens.get_by_token(raw_refresh)
        if stored is not None and stored.revoked_at is None:
            stored.revoked_at = datetime.now(UTC)

    async def revoke_all_sessions(self, user_id: uuid.UUID) -> int:
        tokens = await self.uow.refresh_tokens.list_active_for_user(user_id)
        now = datetime.now(UTC)
        for t in tokens:
            t.revoked_at = now
        return len(tokens)

    # ------------------------------------------------------------------ email verification
    async def verify_email(self, *, token: str) -> None:
        try:
            payload = decode_purpose_token(token, "email_verify")
        except Exception as exc:
            raise ValidationAppError("Invalid or expired verification link", code="token_invalid") from exc
        user = await self.uow.users.get(uuid.UUID(payload["sub"]))
        if user is None:
            raise NotFoundError("User not found")
        user.is_email_verified = True
        self.uow.audit.record(action="user.email_verified", actor_user_id=user.id)

    async def create_email_verification_token(self, user: User) -> str:
        return create_purpose_token(str(user.id), "email_verify", ttl_seconds=settings.email_verify_ttl_seconds)

    # ------------------------------------------------------------------ password reset
    async def request_password_reset(self, *, email: str) -> str | None:
        """Queue a reset email and return the token; None if the account does not exist (no enumeration)."""
        user = await self.uow.users.get_by_email(email.strip().lower())
        if user is None:
            return None
        token = create_purpose_token(
            str(user.id), "password_reset", ttl_seconds=settings.password_reset_ttl_seconds
        )
        self.uow.notifications.enqueue(
            template="password_reset", user_id=user.id, context={"email": user.email, "token": token}
        )
        return token

    async def reset_password(self, *, token: str, new_password: str) -> None:
        try:
            payload = decode_purpose_token(token, "password_reset")
        except Exception as exc:
            raise ValidationAppError("Invalid or expired reset link", code="token_invalid") from exc
        user = await self.uow.users.get(uuid.UUID(payload["sub"]))
        if user is None:
            raise NotFoundError("User not found")
        user.password_hash = hash_password(new_password)
        await self.revoke_all_sessions(user.id)
        self.uow.audit.record(action="user.password_reset", actor_user_id=user.id)

    # ------------------------------------------------------------------ TOTP enrolment
    async def setup_mfa(self, user: User) -> MfaSetupResponse:
        existing = await self.uow.mfa.get_active_for_user(user.id)
        if existing is not None:
            raise ConflictError("MFA is already enabled", code="mfa_already_enabled")

        # Replace any half-finished enrolment.
        pending = await self.uow.mfa.get_pending_for_user(user.id)
        if pending is not None:
            await self.uow.mfa.delete(pending)

        secret = generate_totp_secret()
        recovery = generate_recovery_codes()
        cred = MfaCredential(
            user_id=user.id,
            type="totp",
            secret_encrypted=encrypt_str(secret),
            recovery_codes_hashed=[hash_token(c) for c in recovery],
            is_active=False,
        )
        self.uow.mfa.add(cred)

        uri = totp_provisioning_uri(secret, account_name=user.email)
        return MfaSetupResponse(secret=secret, otpauth_uri=uri, qr_svg=_qr_svg(uri), recovery_codes=recovery)

    async def enable_mfa(self, user: User, code: str) -> None:
        cred = await self.uow.mfa.get_pending_for_user(user.id)
        if cred is None:
            raise ValidationAppError("Start MFA setup first", code="mfa_not_started")
        secret = decrypt_str(cred.secret_encrypted)
        if not verify_totp(secret, code):
            raise ValidationAppError("Invalid MFA code", code="mfa_code_invalid")
        cred.is_active = True
        self.uow.audit.record(action="user.mfa_enabled", actor_user_id=user.id)

    async def disable_mfa(self, user: User) -> None:
        cred = await self.uow.mfa.get_active_for_user(user.id)
        if cred is not None:
            await self.uow.mfa.delete(cred)
            self.uow.audit.record(action="user.mfa_disabled", actor_user_id=user.id)

    # ------------------------------------------------------------------ me
    async def build_me(self, user: User) -> MeResponse:
        memberships = await self.uow.memberships.list_for_user(user.id)
        items = [
            MembershipPublic(
                organization_id=m.organization_id,
                organization_name=m.organization.name,
                organization_slug=m.organization.slug,
                role=m.role.name,
                status=m.status,
            )
            for m in memberships
            if m.status == MembershipStatus.ACTIVE
        ]
        return MeResponse(user=UserPublic.model_validate(user), memberships=items)

    # ------------------------------------------------------------------ internals
    def _verify_mfa_code(self, cred: MfaCredential, code: str) -> bool:
        secret = decrypt_str(cred.secret_encrypted)
        if verify_totp(secret, code):
            return True
        # Fall back to single-use recovery codes.
        code_hash = hash_token(code.strip())
        if code_hash in cred.recovery_codes_hashed:
            cred.recovery_codes_hashed = [c for c in cred.recovery_codes_hashed if c != code_hash]
            return True
        return False

    def _org_from_access(self, user: User) -> uuid.UUID | None:
        active = [m for m in user.memberships if m.status == MembershipStatus.ACTIVE]
        return active[0].organization_id if active else None

    async def _issue_token_pair(
        self,
        user: User,
        *,
        org_id: uuid.UUID | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
        device_label: str | None = None,
    ) -> TokenPair:
        membership = None
        if org_id is not None:
            membership = await self.uow.memberships.get_for_user_org(user.id, org_id)
        if membership is None:
            memberships = await self.uow.memberships.list_for_user(user.id)
            membership = next((m for m in memberships if m.status == MembershipStatus.ACTIVE), None)

        scopes: list[str] = []
        resolved_org: str | None = None
        if membership is not None:
            resolved_org = str(membership.organization_id)
            scopes = sorted(membership.role.permission_codes)

        access = create_access_token(
            subject=str(user.id),
            org_id=resolved_org,
            scopes=scopes,
            extra={"email": user.email, "sa": user.is_superadmin},
        )

        jti = uuid.uuid4().hex
        raw_refresh = create_refresh_token_jwt(str(user.id), jti)
        self.uow.refresh_tokens.add(
            RefreshToken(
                user_id=user.id,
                token_hash=hash_token(raw_refresh),
                device_label=device_label,
                ip=ip,
                user_agent=(user_agent or "")[:512] or None,
                expires_at=datetime.now(UTC) + timedelta(seconds=settings.refresh_token_ttl_seconds),
            )
        )
        return TokenPair(
            access_token=access,
            refresh_token=raw_refresh,
            expires_in=settings.access_token_ttl_seconds,
        )


def _qr_svg(data: str) -> str:
    """Render an otpauth URI to an inline, browser-renderable SVG (see ``core.utils.qr_svg``)."""
    from app.core.utils import qr_svg

    return qr_svg(data)
