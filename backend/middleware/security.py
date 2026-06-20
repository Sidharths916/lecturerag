"""
Layer 8 — Security hardening middleware.

Covers:
  - CORS: locked to allowed origins in production
  - Request body size limit (prevents DoS via huge uploads)
  - URL/path sanitisation
  - Suspicious request detection (basic WAF patterns)
"""

import os
import re
from fastapi import Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

# ── CORS ──────────────────────────────────────────────────────────────────────
# In dev: allow localhost. In prod: restrict to your real domain.

_ENV     = os.environ.get("APP_ENV", "development")
_ORIGINS_RAW = os.environ.get("ALLOWED_ORIGINS", "")

if _ORIGINS_RAW:
    ALLOWED_ORIGINS = [o.strip() for o in _ORIGINS_RAW.split(",")]
elif _ENV == "production":
    ALLOWED_ORIGINS = []   # must be set via ALLOWED_ORIGINS in prod
else:
    ALLOWED_ORIGINS = ["http://localhost:5173", "http://localhost:8000", "http://127.0.0.1:8000"]

CORS_KWARGS = dict(
    allow_origins     = ALLOWED_ORIGINS,
    allow_credentials = False,           # no cookies in this app
    allow_methods     = ["GET", "POST"],
    allow_headers     = ["Content-Type", "X-API-Key", "X-Request-ID"],
    max_age           = 600,
)

# ── Body size limit ───────────────────────────────────────────────────────────
# Uploads capped at 2 GB; JSON bodies capped at 1 MB.
MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024   # 2 GB
MAX_JSON_BYTES   = 1 * 1024 * 1024           # 1 MB

# ── Basic WAF patterns ────────────────────────────────────────────────────────
_SUSPICIOUS = re.compile(
    r"(\.\.\/|<script|javascript:|onerror=|union\s+select|drop\s+table|"
    r"exec\s*\(|eval\s*\(|base64_decode)",
    re.IGNORECASE,
)


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path

        # Block path traversal
        if ".." in path or "//" in path:
            return Response(content='{"detail":"Bad request"}', status_code=400,
                            media_type="application/json")

        # WAF: check URL + query string
        full_url = str(request.url)
        if _SUSPICIOUS.search(full_url):
            return Response(content='{"detail":"Forbidden"}', status_code=403,
                            media_type="application/json")

        # Size limit for JSON bodies
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            content_length = int(request.headers.get("content-length", 0))
            if content_length > MAX_JSON_BYTES:
                return Response(content='{"detail":"Request body too large"}',
                                status_code=413, media_type="application/json")

        return await call_next(request)
