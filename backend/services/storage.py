"""
Layer 3 — Storage abstraction.

Dev:  local filesystem  (default, zero config)
Prod: AWS S3 / Cloudflare R2  (set STORAGE_BACKEND=s3 + S3_* env vars)

Usage:
  store = get_storage()
  url   = await store.put("jobs/abc/frame_0.jpg", data, content_type="image/jpeg")
  data  = await store.get("jobs/abc/frame_0.jpg")
  await store.delete("jobs/abc/frame_0.jpg")
"""

import asyncio
import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

from backend.config import get_settings


class StorageBackend(ABC):
    @abstractmethod
    async def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        """Upload data, return public/presigned URL."""

    @abstractmethod
    async def get(self, key: str) -> Optional[bytes]:
        """Download data by key, or None if not found."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Delete object by key."""

    @abstractmethod
    async def exists(self, key: str) -> bool:
        """Check if key exists."""


class LocalStorage(StorageBackend):
    """Stores files under TMP_DIR. Suitable for dev and single-instance deploys."""

    def __init__(self, base_dir: str):
        self.base = Path(base_dir)
        self.base.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        # Sanitise to prevent path traversal
        safe = Path(key.lstrip("/"))
        return self.base / safe

    async def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, p.write_bytes, data)
        return f"/api/storage/{key}"   # served via media router

    async def get(self, key: str) -> Optional[bytes]:
        p = self._path(key)
        if not p.exists():
            return None
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, p.read_bytes)

    async def delete(self, key: str) -> None:
        p = self._path(key)
        if p.exists():
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, p.unlink)

    async def exists(self, key: str) -> bool:
        return self._path(key).exists()


class S3Storage(StorageBackend):
    """
    AWS S3 / Cloudflare R2 backend.
    Requires: boto3, env vars S3_BUCKET, S3_REGION, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY.
    For R2: also set S3_ENDPOINT_URL=https://<account>.r2.cloudflarestorage.com
    """

    def __init__(self):
        import boto3  # type: ignore
        self.bucket   = os.environ["S3_BUCKET"]
        endpoint      = os.environ.get("S3_ENDPOINT_URL")
        region        = os.environ.get("S3_REGION", "us-east-1")
        self._client  = boto3.client(
            "s3",
            region_name=region,
            **({"endpoint_url": endpoint} if endpoint else {}),
        )
        self._public_base = os.environ.get("S3_PUBLIC_BASE", "")

    async def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            lambda: self._client.put_object(
                Bucket=self.bucket, Key=key, Body=data, ContentType=content_type
            ),
        )
        if self._public_base:
            return f"{self._public_base.rstrip('/')}/{key}"
        # Return presigned URL valid for 1 hour
        return await loop.run_in_executor(
            None,
            lambda: self._client.generate_presigned_url(
                "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=3600
            ),
        )

    async def get(self, key: str) -> Optional[bytes]:
        import botocore.exceptions  # type: ignore
        loop = asyncio.get_event_loop()
        try:
            resp = await loop.run_in_executor(
                None,
                lambda: self._client.get_object(Bucket=self.bucket, Key=key),
            )
            return resp["Body"].read()
        except botocore.exceptions.ClientError:
            return None

    async def delete(self, key: str) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            lambda: self._client.delete_object(Bucket=self.bucket, Key=key),
        )

    async def exists(self, key: str) -> bool:
        import botocore.exceptions  # type: ignore
        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(
                None,
                lambda: self._client.head_object(Bucket=self.bucket, Key=key),
            )
            return True
        except botocore.exceptions.ClientError:
            return False


# ── Singleton factory ─────────────────────────────────────────────────────────

_storage: Optional[StorageBackend] = None


def get_storage() -> StorageBackend:
    global _storage
    if _storage is None:
        backend = os.environ.get("STORAGE_BACKEND", "local").lower()
        if backend == "s3":
            _storage = S3Storage()
        else:
            settings = get_settings()
            _storage = LocalStorage(settings.tmp_dir)
    return _storage
