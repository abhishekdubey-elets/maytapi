"""User, refresh-token, and MFA repositories."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.security import hash_token
from app.models.user import MfaCredential, RefreshToken, User
from app.repositories.base import SQLAlchemyRepository


class UserRepository(SQLAlchemyRepository[User]):
    model = User

    async def get_by_email(self, email: str) -> User | None:
        stmt = select(User).where(User.email == email.strip().lower())
        return await self._one(stmt)

    async def get_with_memberships(self, user_id: uuid.UUID) -> User | None:
        stmt = (
            select(User)
            .where(User.id == user_id)
            .options(selectinload(User.memberships), selectinload(User.mfa_credentials))
        )
        return await self._one(stmt)

    async def email_exists(self, email: str) -> bool:
        return await self.get_by_email(email) is not None


class RefreshTokenRepository(SQLAlchemyRepository[RefreshToken]):
    model = RefreshToken

    async def get_by_token(self, raw_token: str) -> RefreshToken | None:
        stmt = select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_token))
        return await self._one(stmt)

    async def list_active_for_user(self, user_id: uuid.UUID) -> list[RefreshToken]:
        stmt = select(RefreshToken).where(
            RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
        )
        return list(await self._all(stmt))


class MfaRepository(SQLAlchemyRepository[MfaCredential]):
    model = MfaCredential

    async def get_active_for_user(self, user_id: uuid.UUID) -> MfaCredential | None:
        stmt = select(MfaCredential).where(
            MfaCredential.user_id == user_id, MfaCredential.is_active.is_(True)
        )
        return await self._one(stmt)

    async def get_pending_for_user(self, user_id: uuid.UUID) -> MfaCredential | None:
        stmt = select(MfaCredential).where(
            MfaCredential.user_id == user_id, MfaCredential.is_active.is_(False)
        )
        return await self._one(stmt)
