"""Opaque cursor (keyset) pagination.

Keyset pagination on ``(created_at, id)`` is stable under inserts and O(log n) — far better than OFFSET for
the large, append-heavy tables (messages, deliveries, events). The cursor is an opaque base64 blob so clients
never depend on its shape.
"""

from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Generic, TypeVar

import orjson
from sqlalchemy import Select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")


@dataclass
class PageResult(Generic[T]):
    items: list[T]
    next_cursor: str | None
    has_more: bool


def encode_cursor(created_at: datetime, id_: uuid.UUID) -> str:
    raw = orjson.dumps({"t": created_at.isoformat(), "i": str(id_)})
    return base64.urlsafe_b64encode(raw).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    raw = orjson.loads(base64.urlsafe_b64decode(cursor.encode()))
    return datetime.fromisoformat(raw["t"]), uuid.UUID(raw["i"])


async def keyset_paginate(
    session: AsyncSession, stmt: Select[Any], model: Any, *, limit: int, cursor: str | None
) -> PageResult[Any]:
    """Apply descending keyset pagination to ``stmt`` and execute it.

    ``stmt`` must select ``model`` and must NOT already carry ORDER BY/LIMIT.
    """
    if cursor:
        c_created, c_id = decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                model.created_at < c_created,
                and_(model.created_at == c_created, model.id < c_id),
            )
        )
    stmt = stmt.order_by(model.created_at.desc(), model.id.desc()).limit(limit + 1)

    rows = list((await session.execute(stmt)).scalars().all())
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = encode_cursor(items[-1].created_at, items[-1].id) if has_more and items else None
    return PageResult(items=items, next_cursor=next_cursor, has_more=has_more)
