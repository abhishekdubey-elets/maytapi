"""Authentication routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status

from app.api.deps import UserPrincipal, get_current_user, get_uow
from app.core.logging import get_logger
from app.db.uow import UnitOfWork
from app.schemas.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    MeResponse,
    MfaSetupResponse,
    MfaVerifyRequest,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenPair,
    UserPublic,
    VerifyEmailRequest,
)
from app.schemas.common import Message
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])
logger = get_logger("auth")


def _ctx(request: Request) -> tuple[str | None, str | None]:
    ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else None
    )
    return ip or None, request.headers.get("user-agent")


@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register(req: RegisterRequest, request: Request, uow: UnitOfWork = Depends(get_uow)) -> TokenPair:
    ip, ua = _ctx(request)
    service = AuthService(uow)
    tokens, verify_token = await service.register(
        email=req.email,
        password=req.password,
        full_name=req.full_name,
        organization_name=req.organization_name,
        ip=ip,
        user_agent=ua,
    )
    await uow.commit()
    # In production the verification email is sent by the email worker; here we log it for dev visibility.
    logger.info("email_verification_issued", email=req.email, token_preview=verify_token[:12])
    return tokens


@router.post("/login", response_model=None)
async def login(req: LoginRequest, request: Request, uow: UnitOfWork = Depends(get_uow)) -> object:
    ip, ua = _ctx(request)
    result = await AuthService(uow).authenticate(email=req.email, password=req.password, ip=ip, user_agent=ua)
    await uow.commit()
    return result


@router.post("/mfa/verify", response_model=TokenPair)
async def mfa_verify(req: MfaVerifyRequest, request: Request, uow: UnitOfWork = Depends(get_uow)) -> TokenPair:
    ip, ua = _ctx(request)
    tokens = await AuthService(uow).verify_mfa(mfa_token=req.mfa_token, code=req.code, ip=ip, user_agent=ua)
    await uow.commit()
    return tokens


@router.post("/refresh", response_model=TokenPair)
async def refresh(req: RefreshRequest, request: Request, uow: UnitOfWork = Depends(get_uow)) -> TokenPair:
    ip, ua = _ctx(request)
    tokens = await AuthService(uow).refresh(raw_refresh=req.refresh_token, ip=ip, user_agent=ua)
    await uow.commit()
    return tokens


@router.post("/logout", response_model=Message)
async def logout(req: RefreshRequest, uow: UnitOfWork = Depends(get_uow)) -> Message:
    await AuthService(uow).logout(raw_refresh=req.refresh_token)
    await uow.commit()
    return Message(message="Logged out")


@router.post("/verify-email", response_model=Message)
async def verify_email(req: VerifyEmailRequest, uow: UnitOfWork = Depends(get_uow)) -> Message:
    await AuthService(uow).verify_email(token=req.token)
    await uow.commit()
    return Message(message="Email verified")


@router.post("/password/forgot", response_model=Message)
async def forgot_password(req: ForgotPasswordRequest, uow: UnitOfWork = Depends(get_uow)) -> Message:
    token = await AuthService(uow).request_password_reset(email=req.email)
    await uow.commit()
    if token:
        # The token itself is never logged — it is a bearer credential; it goes out by email only.
        logger.info("password_reset_issued", email=req.email)
    # Always the same response — no account enumeration.
    return Message(message="If that email exists, a reset link has been sent")


@router.post("/password/reset", response_model=Message)
async def reset_password(req: ResetPasswordRequest, uow: UnitOfWork = Depends(get_uow)) -> Message:
    await AuthService(uow).reset_password(token=req.token, new_password=req.new_password)
    await uow.commit()
    return Message(message="Password updated")


@router.get("/me", response_model=MeResponse)
async def me(principal: UserPrincipal = Depends(get_current_user), uow: UnitOfWork = Depends(get_uow)) -> MeResponse:
    return await AuthService(uow).build_me(principal.user)


# --- 2FA enrolment (requires an authenticated session) -------------------------------------------
@router.post("/mfa/setup", response_model=MfaSetupResponse)
async def mfa_setup(
    principal: UserPrincipal = Depends(get_current_user), uow: UnitOfWork = Depends(get_uow)
) -> MfaSetupResponse:
    resp = await AuthService(uow).setup_mfa(principal.user)
    await uow.commit()
    return resp


@router.post("/mfa/enable", response_model=Message)
async def mfa_enable(
    req: MfaVerifyRequest,
    principal: UserPrincipal = Depends(get_current_user),
    uow: UnitOfWork = Depends(get_uow),
) -> Message:
    await AuthService(uow).enable_mfa(principal.user, req.code)
    await uow.commit()
    return Message(message="Two-factor authentication enabled")


@router.post("/mfa/disable", response_model=Message)
async def mfa_disable(
    principal: UserPrincipal = Depends(get_current_user), uow: UnitOfWork = Depends(get_uow)
) -> Message:
    await AuthService(uow).disable_mfa(principal.user)
    await uow.commit()
    return Message(message="Two-factor authentication disabled")


@router.post("/sessions/revoke-all", response_model=Message)
async def revoke_all_sessions(
    principal: UserPrincipal = Depends(get_current_user), uow: UnitOfWork = Depends(get_uow)
) -> Message:
    count = await AuthService(uow).revoke_all_sessions(principal.user_id)
    await uow.commit()
    return Message(message=f"Revoked {count} session(s)")


@router.get("/profile", response_model=UserPublic)
async def profile(principal: UserPrincipal = Depends(get_current_user)) -> UserPublic:
    return UserPublic.model_validate(principal.user)
