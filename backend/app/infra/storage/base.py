"""Storage port — the interface every backend (S3, local) implements."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass
class StoredObject:
    key: str
    size_bytes: int
    content_type: str
    sha256: str


@runtime_checkable
class Storage(Protocol):
    """Object storage abstraction. All methods are async (sync SDKs run in a threadpool)."""

    async def put(self, key: str, data: bytes, *, content_type: str) -> StoredObject: ...

    async def get(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None: ...

    async def exists(self, key: str) -> bool: ...

    async def presigned_get_url(self, key: str, *, expires: int = 3600) -> str: ...

    async def presigned_put_url(self, key: str, *, content_type: str, expires: int = 3600) -> str: ...


def build_object_key(organization_id: uuid.UUID, device_id: uuid.UUID | None, filename: str) -> str:
    """Namespace object keys per tenant/device so listings and lifecycle rules stay clean."""
    device_part = f"device/{device_id}/" if device_id else "uploads/"
    safe = filename.replace("/", "_").replace("..", "_")
    return f"org/{organization_id}/{device_part}{uuid.uuid4().hex}_{safe}"
