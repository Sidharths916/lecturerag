"""
Rate limiting middleware — Layer 2 (API hardening) + Layer 10 (rate limiting).

Strategy:
  - Sliding window counter per (IP, endpoint-class)
  - Separate limits for submit (expensive) vs status/query (cheap)
  - 429 with Retry-After header on breach
  - In-memory store (swap for Redis in multi-instance deployment)
"""

import time
import asyncio
from collections import defaultdict, deque
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware


# Limits: (max_requests, window_seconds)
LIMITS = {
    "submit":  (10,  3600),   # 10 submit jobs per IP per hour
    "ask":     (60,  3600),   # 60 Q&A queries per IP per hour
    "status":  (300, 3600),   # 300 status polls per IP per hour
    "default": (200, 3600),   # everything else
}


def _classify(path: str) -> str:
    if path.startswith("/api/process"):
        return "submit"
    if path.startswith("/api/ask"):
        return "ask"
    if path.startswith("/api/status"):
        return "status"
    return "default"


class SlidingWindowCounter:
    def __init__(self, limit: int, window_sec: int):
        self.limit  = limit
        self.window = window_sec
        self._store: dict[str, deque] = defaultdict(deque)
        self._lock  = asyncio.Lock()

    async def is_allowed(self, key: str) -> tuple[bool, int]:
        """Returns (allowed, retry_after_sec)."""
        async with self._lock:
            now    = time.time()
            bucket = self._store[key]
            # Evict expired timestamps
            while bucket and bucket[0] < now - self.window:
                bucket.popleft()
            if len(bucket) >= self.limit:
                retry_after = int(self.window - (now - bucket[0])) + 1
                return False, retry_after
            bucket.append(now)
            return True, 0


_counters: dict[str, SlidingWindowCounter] = {
    cls: SlidingWindowCounter(lim, win) for cls, (lim, win) in LIMITS.items()
}


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Only rate-limit API endpoints
        if not request.url.path.startswith("/api/"):
            return await call_next(request)

        ip    = request.client.host if request.client else "unknown"
        cls   = _classify(request.url.path)
        key   = f"{ip}:{cls}"
        allowed, retry_after = await _counters[cls].is_allowed(key)

        if not allowed:
            return Response(
                content='{"detail":"Rate limit exceeded"}',
                status_code=429,
                media_type="application/json",
                headers={
                    "Retry-After":      str(retry_after),
                    "X-RateLimit-Limit": str(LIMITS[cls][0]),
                },
            )

        response = await call_next(request)
        # Expose remaining headroom
        response.headers["X-RateLimit-Limit"] = str(LIMITS[cls][0])
        return response
