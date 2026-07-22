"""FastAPI dependencies: DB/UoW, JWT auth, org resolution, RBAC, and API-key auth.

Two principal types:
  * :class:`UserPrincipal` — a dashboard user authenticated by JWT, scoped to one org, carrying the
    permission set resolved from their role in that org.
  * :class:`ApiPrincipal` — a machine caller authenticated by API key, scoped to the key's org, carrying the
    key's scopes.
"""

from __future__ import annotations

import ipaddress
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import jwt
from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.logging import bind_context
from app.core.security import decode_token, parse_api_key_prefix, verify_api_key
from app.db.uow import UnitOfWork
from app.domain.enums import MembershipStatus, OrgStatus, UserStatus
from app.domain.permissions import ALL_PERMISSIONS
from app.models.api_key import ApiKey
from app.models.user import User

_bearer = HTTPBearer(auto_error=False, description="JWT access token or API key")


# ---------------------------------------------------------------------------- DB / UoW
async def get_uow() -> AsyncIterator[UnitOfWork]:
    """Yield a request-scoped Unit of Work. Writes must call ``uow.commit()`` explicitly."""
    async with UnitOfWork() as uow:
        yield uow


# ---------------------------------------------------------------------------- principals
@dataclass
class UserPrincipal:
    user: User
    org_id: uuid.UUID | None
    permissions: frozenset[str]
    is_superadmin: bool

    @property
    def user_id(self) -> uuid.UUID:
        return self.user.id

    def require(self, *codes: str) -> None:
        if self.is_superadmin:
            return
        missing = [c for c in codes if c not in self.permissions]
        if missing:
            raise PermissionDeniedError(f"Missing permission: {', '.join(missing)}")


@dataclass
class ApiPrincipal:
    api_key: ApiKey
    org_id: uuid.UUID
    scopes: frozenset[str]

    def require(self, *codes: str) -> None:
        missing = [c for c in codes if c not in self.scopes]
        if missing:
            raise PermissionDeniedError(f"API key missing scope: {', '.join(missing)}")


def _client_ip(request: Request) -> str | None:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else None


# ---------------------------------------------------------------------------- JWT user auth
async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    uow: UnitOfWork = Depends(get_uow),
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
) -> UserPrincipal:
    if credentials is None or not credentials.credentials:
        raise AuthenticationError("Authentication required")
    token = credentials.credentials
    try:
        payload = decode_token(token, expected_type="access")
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Access token expired", code="token_expired") from exc
    except jwt.PyJWTError as exc:
        raise AuthenticationError("Invalid access token", code="token_invalid") from exc

    user = await uow.users.get_with_memberships(uuid.UUID(payload["sub"]))
    if user is None or user.status != UserStatus.ACTIVE:
        raise AuthenticationError("Account unavailable", code="account_disabled")

    # Resolve the active org: explicit header wins, else the token's org claim.
    org_id: uuid.UUID | None = None
    requested = x_org_id or payload.get("org")
    if requested:
        try:
            org_id = uuid.UUID(str(requested))
        except ValueError as exc:
            raise AuthenticationError("Invalid organization id", code="org_invalid") from exc

    permissions: frozenset[str] = frozenset()
    if org_id is not None:
        membership = await uow.memberships.get_for_user_org(user.id, org_id)
        if membership is None or membership.status != MembershipStatus.ACTIVE:
            raise PermissionDeniedError("You are not a member of this organization")
        org = await uow.organizations.get(org_id)
        if org is None or org.status != OrgStatus.ACTIVE:
            raise PermissionDeniedError("Organization is not active")
        permissions = frozenset(membership.role.permission_codes)

    bind_context(user_id=str(user.id), org_id=str(org_id) if org_id else None)
    return UserPrincipal(
        user=user, org_id=org_id, permissions=permissions, is_superadmin=user.is_superadmin
    )


async def require_org(principal: UserPrincipal = Depends(get_current_user)) -> UserPrincipal:
    """Like :func:`get_current_user` but requires an org context to be resolved."""
    if principal.org_id is None:
        raise PermissionDeniedError("An organization context is required (set the X-Org-Id header)")
    return principal


def require_permission(*codes: str):  # noqa: ANN201 - returns a dependency callable
    """Dependency factory enforcing that the user holds all ``codes`` in the active org."""
    for c in codes:
        assert c in ALL_PERMISSIONS, f"unknown permission {c}"  # noqa: S101

    async def _dep(principal: UserPrincipal = Depends(require_org)) -> UserPrincipal:
        principal.require(*codes)
        return principal

    return _dep


def require_superadmin(principal: UserPrincipal = Depends(get_current_user)) -> UserPrincipal:
    if not principal.is_superadmin:
        raise PermissionDeniedError("Superadmin access required")
    return principal


# ---------------------------------------------------------------------------- API-key auth
async def get_api_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    uow: UnitOfWork = Depends(get_uow),
) -> ApiPrincipal:
    if credentials is None or not credentials.credentials:
        raise AuthenticationError("API key required")
    secret = credentials.credentials
    prefix = parse_api_key_prefix(secret)
    if prefix is None:
        raise AuthenticationError("Malformed API key", code="apikey_invalid")

    candidates = await uow.api_keys.list_by_prefix(prefix)
    matched: ApiKey | None = next((k for k in candidates if verify_api_key(secret, k.key_hash)), None)
    if matched is None or not matched.is_active:
        raise AuthenticationError("Invalid or revoked API key", code="apikey_invalid")

    # IP allowlist enforcement.
    if matched.ip_allowlist:
        ip = _client_ip(request)
        if ip is None or not _ip_allowed(ip, matched.ip_allowlist):
            raise PermissionDeniedError("Source IP not allowed for this API key", code="ip_not_allowed")

    org = await uow.organizations.get(matched.organization_id)
    if org is None or org.status != OrgStatus.ACTIVE:
        raise PermissionDeniedError("Organization is not active")

    bind_context(org_id=str(matched.organization_id))
    return ApiPrincipal(
        api_key=matched, org_id=matched.organization_id, scopes=frozenset(matched.scopes)
    )


def require_scope(*codes: str):  # noqa: ANN201
    """Dependency factory enforcing an API key holds all ``codes``."""

    async def _dep(principal: ApiPrincipal = Depends(get_api_principal)) -> ApiPrincipal:
        principal.require(*codes)
        return principal

    return _dep


# ---------------------------------------------------------------------------- unified org context
@dataclass
class OrgContext:
    """Org-scoped caller — either a dashboard user (JWT) or a machine (API key)."""

    org_id: uuid.UUID
    permissions: frozenset[str]
    actor_user_id: uuid.UUID | None
    api_key_id: uuid.UUID | None

    def require(self, *codes: str) -> None:
        missing = [c for c in codes if c not in self.permissions]
        if missing:
            raise PermissionDeniedError(f"Missing permission/scope: {', '.join(missing)}")


async def get_org_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    uow: UnitOfWork = Depends(get_uow),
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
) -> OrgContext:
    """Accept an API key *or* a JWT and normalize to an org-scoped context.

    The token shape disambiguates: API keys start with the configured key prefix.
    """
    if credentials is None or not credentials.credentials:
        raise AuthenticationError("Authentication required")

    if credentials.credentials.startswith(settings.api_key_prefix):
        principal = await get_api_principal(request, credentials, uow)
        return OrgContext(
            org_id=principal.org_id, permissions=principal.scopes, actor_user_id=None,
            api_key_id=principal.api_key.id,
        )

    user = await get_current_user(request, credentials, uow, x_org_id)
    if user.org_id is None:
        raise PermissionDeniedError("An organization context is required (set the X-Org-Id header)")
    permissions = frozenset(ALL_PERMISSIONS) if user.is_superadmin else user.permissions
    return OrgContext(
        org_id=user.org_id, permissions=permissions, actor_user_id=user.user_id, api_key_id=None
    )


def require_any(*codes: str):  # noqa: ANN201
    """Dependency factory: require permission/scope ``codes`` from either auth scheme."""

    async def _dep(ctx: OrgContext = Depends(get_org_context)) -> OrgContext:
        ctx.require(*codes)
        return ctx

    return _dep


def _ip_allowed(ip: str, allowlist: list[str]) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for entry in allowlist:
        try:
            if "/" in entry:
                if addr in ipaddress.ip_network(entry, strict=False):
                    return True
            elif addr == ipaddress.ip_address(entry):
                return True
        except ValueError:
            continue
    return False
