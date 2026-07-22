"""Shared schema building blocks."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ORMModel(BaseModel):
    """Base for response models read from ORM objects."""

    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    """Cursor-paginated response envelope."""

    data: list[T]
    next_cursor: str | None = None
    has_more: bool = False


class PaginationParams(BaseModel):
    limit: int = Field(default=50, ge=1, le=200)
    cursor: str | None = None


class Message(BaseModel):
    """Generic acknowledgement response."""

    message: str
    ok: bool = True
