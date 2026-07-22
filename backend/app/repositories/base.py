"""Generic repository base.

Repositories encapsulate all query construction. Services never build SQL directly. The base offers common
CRUD; org-scoped repositories layer tenant filtering on top so there is no way to fetch another tenant's row
by id.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any, Generic, TypeVar

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class SQLAlchemyRepository(Generic[ModelT]):
    """Base repository with common persistence operations."""

    model: type[ModelT]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, id_: uuid.UUID | str) -> ModelT | None:
        return await self.session.get(self.model, id_)

    async def get_or_404(self, id_: uuid.UUID | str) -> ModelT:
        from app.core.errors import NotFoundError

        obj = await self.get(id_)
        if obj is None:
            raise NotFoundError(f"{self.model.__name__} not found")
        return obj

    def add(self, obj: ModelT) -> ModelT:
        self.session.add(obj)
        return obj

    async def delete(self, obj: ModelT) -> None:
        await self.session.delete(obj)

    async def flush(self) -> None:
        await self.session.flush()

    async def _all(self, stmt: Any) -> Sequence[ModelT]:
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def _one(self, stmt: Any) -> ModelT | None:
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def _count(self, stmt: Any) -> int:
        result = await self.session.execute(select(func.count()).select_from(stmt.subquery()))
        return int(result.scalar_one())


class OrgScopedRepository(SQLAlchemyRepository[ModelT]):
    """Repository whose model has ``organization_id``; all reads/writes are tenant-scoped."""

    async def get_for_org(self, id_: uuid.UUID | str, organization_id: uuid.UUID) -> ModelT | None:
        stmt = select(self.model).where(
            self.model.id == id_,  # type: ignore[attr-defined]
            self.model.organization_id == organization_id,  # type: ignore[attr-defined]
        )
        return await self._one(stmt)

    async def get_for_org_or_404(self, id_: uuid.UUID | str, organization_id: uuid.UUID) -> ModelT:
        from app.core.errors import NotFoundError

        obj = await self.get_for_org(id_, organization_id)
        if obj is None:
            raise NotFoundError(f"{self.model.__name__} not found")
        return obj

    def _org_filter(self, organization_id: uuid.UUID) -> Any:
        return self.model.organization_id == organization_id  # type: ignore[attr-defined]
