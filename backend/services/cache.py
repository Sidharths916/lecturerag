"""
Layer 10 — Caching.

Dev:  in-memory LRU dict with TTL
Prod: Redis (set CACHE_BACKEND=redis + REDIS_URL env var)

Used for:
  - GET /api/summary/{job_id}   → cache once ready, TTL = job TTL
  - GET /api/job/{job_id}/meta  → cache indefinitely once ready
  - Q&A answers for identical (job_id, question) pairs
"""

import asyncio
import hashlib
import json
import os
import time
from typing import Any, Optional


class InMemoryCache:
    def __init__(self):
        self._store: dict[str, tuple[Any, float]] = {}   # key → (value, expires_at)
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> Optional[Any]:
        async with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if expires_at > 0 and time.time() > expires_at:
                del self._store[key]
                return None
            return value

    async def set(self, key: str, value: Any, ttl_sec: int = 0) -> None:
        async with self._lock:
            expires_at = (time.time() + ttl_sec) if ttl_sec > 0 else 0
            self._store[key] = (value, expires_at)

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._store.pop(key, None)

    async def delete_prefix(self, prefix: str) -> None:
        async with self._lock:
            keys = [k for k in self._store if k.startswith(prefix)]
            for k in keys:
                del self._store[k]


class RedisCache:
    """Production cache backed by Redis. Requires: redis>=5.0"""

    def __init__(self, url: str):
        import redis.asyncio as aioredis  # type: ignore
        self._r = aioredis.from_url(url, decode_responses=False)

    async def get(self, key: str) -> Optional[Any]:
        raw = await self._r.get(key)
        if raw is None:
            return None
        return json.loads(raw)

    async def set(self, key: str, value: Any, ttl_sec: int = 0) -> None:
        raw = json.dumps(value)
        if ttl_sec > 0:
            await self._r.setex(key, ttl_sec, raw)
        else:
            await self._r.set(key, raw)

    async def delete(self, key: str) -> None:
        await self._r.delete(key)

    async def delete_prefix(self, prefix: str) -> None:
        keys = await self._r.keys(f"{prefix}*")
        if keys:
            await self._r.delete(*keys)


# ── Factory ───────────────────────────────────────────────────────────────────

_cache = None


def get_cache():
    global _cache
    if _cache is None:
        backend = os.environ.get("CACHE_BACKEND", "memory").lower()
        if backend == "redis":
            _cache = RedisCache(os.environ["REDIS_URL"])
        else:
            _cache = InMemoryCache()
    return _cache


# ── Helpers ───────────────────────────────────────────────────────────────────

def qa_cache_key(job_id: str, question: str) -> str:
    q_hash = hashlib.sha256(question.lower().strip().encode()).hexdigest()[:16]
    return f"qa:{job_id}:{q_hash}"


def summary_cache_key(job_id: str) -> str:
    return f"summary:{job_id}"


def meta_cache_key(job_id: str) -> str:
    return f"meta:{job_id}"
