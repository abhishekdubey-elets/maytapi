"""Local filesystem storage backend (development / single-node).

Presigned URLs point at the API's own ``/api/v1/media/{id}/download`` route (signing is enforced there),
so the interface stays uniform with S3.
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

from app.core.config import settings
from app.infra.storage.base import StoredObject


class LocalStorage:
    def __init__(self) -> None:
        self._root = Path(settings.local_storage_dir)
        self._root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self._root / key).resolve()
        if not str(p).startswith(str(self._root.resolve())):
            raise ValueError("path traversal detected")
        return p

    async def put(self, key: str, data: bytes, *, content_type: str) -> StoredObject:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, data)
        return StoredObject(
            key=key, size_bytes=len(data), content_type=content_type, sha256=hashlib.sha256(data).hexdigest()
        )

    async def get(self, key: str) -> bytes:
        return await asyncio.to_thread(self._path(key).read_bytes)

    async def delete(self, key: str) -> None:
        path = self._path(key)
        if path.exists():
            await asyncio.to_thread(path.unlink)

    async def exists(self, key: str) -> bool:
        return self._path(key).exists()

    async def presigned_get_url(self, key: str, *, expires: int = 3600) -> str:
        return f"{settings.api_base_url}{settings.api_v1_prefix}/media/raw/{key}"

    async def presigned_put_url(self, key: str, *, content_type: str, expires: int = 3600) -> str:
        return f"{settings.api_base_url}{settings.api_v1_prefix}/media/raw/{key}"
