"""S3-compatible storage backend (AWS S3 / Cloudflare R2 / MinIO).

boto3 is synchronous; each call runs in the default threadpool via ``asyncio.to_thread`` to stay
non-blocking on the event loop.
"""

from __future__ import annotations

import asyncio
import hashlib

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from app.core.config import settings
from app.infra.storage.base import StoredObject


class S3Storage:
    def __init__(self) -> None:
        self._bucket = settings.s3_bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url or None,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key or None,
            aws_secret_access_key=settings.s3_secret_key or None,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path" if settings.s3_force_path_style else "auto"},
            ),
        )

    async def put(self, key: str, data: bytes, *, content_type: str) -> StoredObject:
        sha = hashlib.sha256(data).hexdigest()
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            Metadata={"sha256": sha},
        )
        return StoredObject(key=key, size_bytes=len(data), content_type=content_type, sha256=sha)

    async def get(self, key: str) -> bytes:
        obj = await asyncio.to_thread(self._client.get_object, Bucket=self._bucket, Key=key)
        return obj["Body"].read()

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)

    async def exists(self, key: str) -> bool:
        try:
            await asyncio.to_thread(self._client.head_object, Bucket=self._bucket, Key=key)
            return True
        except ClientError:
            return False

    async def presigned_get_url(self, key: str, *, expires: int = 3600) -> str:
        return await asyncio.to_thread(
            self._client.generate_presigned_url,
            "get_object",
            Params={"Bucket": self._bucket, "Key": key},
            ExpiresIn=expires,
        )

    async def presigned_put_url(self, key: str, *, content_type: str, expires: int = 3600) -> str:
        return await asyncio.to_thread(
            self._client.generate_presigned_url,
            "put_object",
            Params={"Bucket": self._bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=expires,
        )
