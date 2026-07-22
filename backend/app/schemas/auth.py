"""Authentication request/response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import ORMModel


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)
    organization_name: str = Field(min_length=1, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class MfaVerifyRequest(BaseModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=12)


class RefreshRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class MfaChallenge(BaseModel):
    """Returned by /login when the account has 2FA enabled."""

    mfa_required: bool = True
    mfa_token: str


class MfaSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str
    qr_svg: str
    recovery_codes: list[str]


class UserPublic(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str
    avatar_url: str | None = None
    is_email_verified: bool
    is_superadmin: bool
    has_mfa: bool = False
    last_login_at: datetime | None = None
    created_at: datetime


class MembershipPublic(ORMModel):
    organization_id: uuid.UUID
    organization_name: str
    organization_slug: str
    role: str
    status: str


class MeResponse(BaseModel):
    user: UserPublic
    memberships: list[MembershipPublic]
