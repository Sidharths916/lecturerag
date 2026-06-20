"""
Layer 4 — Auth & Permissions.

Two modes (controlled by AUTH_MODE env var):
  none    — no auth, open access (default dev mode)
  api_key — static API key in X-API-Key header (simple prod gating)
  jwt     — Bearer JWT (for future multi-user / Supabase integration)

Row-level separation: every job is keyed to the caller's identity so
one user cannot read another's results.
"""

import os
import hashlib
import hmac
import time
from typing import Optional

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader, HTTPBearer, HTTPAuthorizationCredentials

# ── Config ────────────────────────────────────────────────────────────────────

AUTH_MODE   = os.environ.get("AUTH_MODE", "none").lower()
# Comma-separated list of valid hashed API keys (sha256 hex of the real key)
# Generate: python -c "import hashlib; print(hashlib.sha256(b'mykey').hexdigest())"
_RAW_HASHES = os.environ.get("API_KEY_HASHES", "")
VALID_HASHES: set[str] = {h.strip() for h in _RAW_HASHES.split(",") if h.strip()}

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
_bearer         = HTTPBearer(auto_error=False)


# ── Identity ──────────────────────────────────────────────────────────────────

class Identity:
    """Represents the authenticated caller."""
    def __init__(self, id: str, role: str = "user"):
        self.id   = id     # unique string — IP for anon, key-hash for api_key, sub for jwt
        self.role = role   # "user" | "admin"

    def __repr__(self):
        return f"Identity(id={self.id!r}, role={self.role!r})"


# ── Resolvers ─────────────────────────────────────────────────────────────────

def _identity_from_ip(request: Request) -> Identity:
    ip = request.client.host if request.client else "unknown"
    return Identity(id=f"anon:{ip}", role="user")


def _identity_from_api_key(api_key: Optional[str], request: Request) -> Identity:
    if not api_key:
        raise HTTPException(status_code=401, detail="X-API-Key header required.")
    key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    if VALID_HASHES and key_hash not in VALID_HASHES:
        raise HTTPException(status_code=403, detail="Invalid API key.")
    return Identity(id=f"key:{key_hash[:12]}", role="user")


def _identity_from_jwt(credentials: Optional[HTTPAuthorizationCredentials]) -> Identity:
    """
    Minimal JWT validation.  For production, swap in python-jose + JWKS from
    Supabase / Auth0:
      from jose import jwt, JWTError
      payload = jwt.decode(token, JWKS, algorithms=["RS256"])
    """
    if not credentials:
        raise HTTPException(status_code=401, detail="Bearer token required.")
    # Placeholder: accept any token starting with "dev." in dev mode
    token = credentials.credentials
    if token.startswith("dev."):
        sub = token[4:] or "dev-user"
        return Identity(id=f"jwt:{sub}", role="user")
    raise HTTPException(status_code=403, detail="Invalid or expired token.")


# ── FastAPI dependency ────────────────────────────────────────────────────────

async def get_identity(
    request: Request,
    api_key: Optional[str] = Security(_api_key_header),
    credentials: Optional[HTTPAuthorizationCredentials] = Security(_bearer),
) -> Identity:
    if AUTH_MODE == "none":
        return _identity_from_ip(request)
    elif AUTH_MODE == "api_key":
        return _identity_from_api_key(api_key, request)
    elif AUTH_MODE == "jwt":
        return _identity_from_jwt(credentials)
    # fallback
    return _identity_from_ip(request)


# ── Row-level ownership check ─────────────────────────────────────────────────

def assert_owns_job(identity: Identity, job_owner_id: str) -> None:
    """Raise 403 if the caller does not own the job."""
    if identity.role == "admin":
        return
    if identity.id != job_owner_id:
        raise HTTPException(status_code=403, detail="Access denied: not your job.")
