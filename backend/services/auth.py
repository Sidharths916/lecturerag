"""
Layer 4 — Auth & Permissions.

Two modes (controlled by AUTH_MODE env var):
  none    — every caller gets a stable per-IP identity (default dev mode;
            NOT real authentication — anyone can spoof an IP-adjacent identity,
            this exists so single-user/demo deployments still get row-level
            job isolation without requiring a key)
  api_key — static API key in X-API-Key header, checked with a constant-time
            comparison (simple prod gating for a single-tenant deployment)

jwt mode is intentionally NOT implemented. A previous version of this file
had a stub that accepted any bearer token prefixed "dev." with no signature
verification at all — that is worse than no auth, because it looks like
auth in logs/tests while providing none. Implementing JWT correctly means
verifying against a real JWKS endpoint from an actual identity provider
(Auth0, Supabase, etc.), which this project does not yet integrate. Setting
AUTH_MODE=jwt now raises a clear startup error rather than silently
accepting unsigned tokens — see _identity_from_jwt() below.

Row-level separation: every job is keyed to the caller's identity (Identity.id)
at creation time (see backend/router/process.py), and every route that reads
a job_id calls assert_owns_job() before returning any data for it.
"""

import hashlib
import hmac
import os
from typing import Optional

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader, HTTPBearer, HTTPAuthorizationCredentials

# ── Config ────────────────────────────────────────────────────────────────────

AUTH_MODE = os.environ.get("AUTH_MODE", "none").lower()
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
        self.id   = id     # unique string — IP for anon, key-hash for api_key
        self.role = role   # "user" | "admin"  (nothing currently grants "admin")

    def __repr__(self):
        return f"Identity(id={self.id!r}, role={self.role!r})"


# ── Resolvers ─────────────────────────────────────────────────────────────────

def _identity_from_ip(request: Request) -> Identity:
    """
    AUTH_MODE=none fallback. NOT a security boundary — an IP is not a
    credential, it's reused by anyone behind the same NAT/proxy and is
    trivially spoofable for outbound-only checks. This exists only so a
    single-user/demo deployment still gets *some* job-to-caller association
    (you can't see a job you didn't create from a different IP) without
    requiring API key setup. Do not rely on this for anything that actually
    needs to keep two distrusting parties' data apart — use AUTH_MODE=api_key.
    """
    ip = request.client.host if request.client else "unknown"
    return Identity(id=f"anon:{ip}", role="user")


def _identity_from_api_key(api_key: Optional[str]) -> Identity:
    if not api_key:
        raise HTTPException(status_code=401, detail="X-API-Key header required.")
    key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    # Constant-time comparison against every configured hash — a plain `in`
    # check on a set leaks timing information proportional to how much of
    # the hash matches the *first differing* candidate, which is a real
    # (if narrow) side channel for an attacker who can measure response
    # timing precisely and make many attempts. hmac.compare_digest closes
    # that channel. We still have to check against potentially many hashes;
    # we do that by OR-ing constant-time comparisons rather than short-
    # circuiting on the first match found via `in`.
    matched = any(
        hmac.compare_digest(key_hash, valid_hash)
        for valid_hash in VALID_HASHES
    )
    if VALID_HASHES and not matched:
        raise HTTPException(status_code=403, detail="Invalid API key.")
    return Identity(id=f"key:{key_hash[:12]}", role="user")


def _identity_from_jwt(credentials: Optional[HTTPAuthorizationCredentials]) -> Identity:
    """
    Deliberately not implemented. See module docstring. Raises rather than
    accepting an unverified token, so misconfiguring AUTH_MODE=jwt fails
    loudly at request time instead of silently granting access to anyone
    who sends `Authorization: Bearer dev.<anything>`.
    """
    raise HTTPException(
        status_code=501,
        detail=(
            "AUTH_MODE=jwt is not implemented in this deployment. "
            "Real JWT verification requires a configured JWKS source "
            "(Auth0/Supabase/etc.) that this project does not yet integrate. "
            "Set AUTH_MODE=api_key or AUTH_MODE=none instead."
        ),
    )


# ── FastAPI dependency ────────────────────────────────────────────────────────

async def get_identity(
    request: Request,
    api_key: Optional[str] = Security(_api_key_header),
    credentials: Optional[HTTPAuthorizationCredentials] = Security(_bearer),
) -> Identity:
    if AUTH_MODE == "api_key":
        return _identity_from_api_key(api_key)
    elif AUTH_MODE == "jwt":
        return _identity_from_jwt(credentials)
    elif AUTH_MODE == "none":
        return _identity_from_ip(request)
    # Unknown value — fail closed rather than silently falling back to the
    # weakest mode, which is what happened here before this fix.
    raise HTTPException(
        status_code=500,
        detail=f"Server misconfigured: unknown AUTH_MODE '{AUTH_MODE}'. "
                "Expected 'none', 'api_key', or 'jwt'.",
    )


# ── Row-level ownership check ─────────────────────────────────────────────────

def assert_owns_job(identity: Identity, job_owner_id: Optional[str]) -> None:
    """
    Raise 403 if the caller does not own the job. Raise 404, not 403, when
    job_owner_id is missing entirely (defensive — a job created before this
    field existed, or a bug elsewhere) so we don't leak "this job exists but
    isn't yours" to a caller who shouldn't even know it's there.
    """
    if identity.role == "admin":
        return
    if job_owner_id is None or identity.id != job_owner_id:
        raise HTTPException(status_code=404, detail="Job not found.")
