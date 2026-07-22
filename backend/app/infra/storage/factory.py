"""Storage backend selection."""

from __future__ import annotations

from app.core.config import settings
from app.infra.storage.base import Storage

_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        if settings.storage_backend == "local":
            from app.infra.storage.local import LocalStorage

            _storage = LocalStorage()
        else:
            from app.infra.storage.s3 import S3Storage

            _storage = S3Storage()
    return _storage
