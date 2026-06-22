"""
Layer 13 — Availability & Recovery.

/api/health   — liveness:   "am I running?"
/api/ready    — readiness:  "can I serve traffic?" (checks deps)
/api/metrics  — internal counters (Prometheus text format)

A CircuitBreaker class is defined below to wrap the active LLM provider
(Gemini by default, Anthropic optionally) so a flaky API doesn't cascade
into total failure. Note: as of this version it is defined but not yet
called from the live request path — see docs/infrastructure-architecture.md
for the full list of components in this state.
"""

import time
import asyncio
from enum import Enum
from typing import Callable, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse
from backend.services.auth import get_identity, Identity

router = APIRouter()

# ── Liveness ──────────────────────────────────────────────────────────────────

@router.get("/health")
async def liveness():
    """Kubernetes/Render liveness probe — just confirms process is alive."""
    return {"status": "ok", "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


# ── Readiness ─────────────────────────────────────────────────────────────────

@router.get("/ready")
async def readiness():
    """
    Readiness probe — checks all critical dependencies.
    Returns 503 if any critical dep is unavailable (takes instance out of LB).
    """
    checks = {}
    status = 200

    # 1. Whisper model loaded
    try:
        from backend.pipeline.transcriber import _whisper_model
        checks["whisper"] = "ok" if _whisper_model is not None else "loading"
        if _whisper_model is None:
            status = 503
    except Exception as e:
        checks["whisper"] = f"error: {e}"; status = 503

    # 2. Embedder loaded
    try:
        from backend.pipeline.indexer import _embedder
        checks["embedder"] = "ok" if _embedder is not None else "loading"
        if _embedder is None:
            status = 503
    except Exception as e:
        checks["embedder"] = f"error: {e}"; status = 503

    # 3. ChromaDB reachable
    try:
        from backend.pipeline.indexer import get_chroma_client
        client = get_chroma_client()
        client.list_collections()
        checks["chromadb"] = "ok"
    except Exception as e:
        checks["chromadb"] = f"error: {e}"; status = 503

    # 4. LLM provider key present (not validated — would cost a real API call)
    from backend.config import get_settings
    settings = get_settings()
    provider = settings.llm_provider.strip().lower()
    if provider == "anthropic":
        key_present = settings.anthropic_api_key.startswith("sk-")
        checks["llm_provider"] = "anthropic"
        checks["anthropic_key"] = "present" if key_present else "missing"
    else:
        key_present = bool(settings.gemini_api_key)
        checks["llm_provider"] = "gemini"
        checks["gemini_key"] = "present" if key_present else "missing"
    if not key_present:
        status = 503

    return JSONResponse({"status": "ok" if status == 200 else "degraded", "checks": checks}, status_code=status)


# ── Internal metrics (Prometheus text format) ─────────────────────────────────

@router.get("/metrics")
async def metrics(identity: Identity = Depends(get_identity)):
    """
    Exposes internal counters in Prometheus text format.
    Scrape with Prometheus or Grafana Agent.

    Gated to role == "admin". As of this version, nothing in the codebase
    grants admin role (see backend/services/auth.py) — every identity is
    "user". That means this endpoint is currently unreachable by design
    until an explicit admin-provisioning path exists, rather than reachable
    by anyone, which was the previous behavior despite the docstring here
    claiming it should be protected.
    """
    if identity.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required.")
    from backend.services.observability import _counters
    lines = ["# LectureRAG internal metrics"]
    for name, value in _counters.items():
        safe = name.replace(".", "_").replace("-", "_")
        lines.append(f"lecturerag_{safe} {value}")
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain")


# ── Circuit breaker ───────────────────────────────────────────────────────────

class CircuitState(Enum):
    CLOSED   = "closed"    # normal — requests pass through
    OPEN     = "open"      # tripped — requests fail fast
    HALF_OPEN= "half_open" # one probe request allowed


class CircuitBreaker:
    """
    Wraps any async callable.
    Opens after `failure_threshold` consecutive failures.
    Tries recovery after `recovery_timeout` seconds.

    Usage:
      cb = CircuitBreaker("anthropic", failure_threshold=5, recovery_timeout=30)
      result = await cb.call(llm_client.ask_question, question, chunks)
    """

    def __init__(self, name: str, failure_threshold: int = 5, recovery_timeout: float = 30.0):
        self.name              = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout  = recovery_timeout
        self._state            = CircuitState.CLOSED
        self._failures         = 0
        self._last_failure_ts  = 0.0
        self._lock             = asyncio.Lock()

    @property
    def state(self) -> CircuitState:
        if self._state == CircuitState.OPEN:
            if time.time() - self._last_failure_ts > self.recovery_timeout:
                return CircuitState.HALF_OPEN
        return self._state

    async def call(self, fn: Callable, *args, **kwargs) -> Any:
        from fastapi import HTTPException
        from backend.services.observability import logger, record_metric

        st = self.state

        if st == CircuitState.OPEN:
            record_metric(f"circuit_breaker.{self.name}.rejected")
            raise HTTPException(
                status_code=503,
                detail=f"Service '{self.name}' is temporarily unavailable. Try again shortly.",
            )

        try:
            result = await fn(*args, **kwargs)
            async with self._lock:
                if st == CircuitState.HALF_OPEN:
                    logger.info("circuit_breaker.recovered", name=self.name)
                self._failures = 0
                self._state    = CircuitState.CLOSED
            return result

        except Exception as exc:
            async with self._lock:
                self._failures        += 1
                self._last_failure_ts  = time.time()
                if self._failures >= self.failure_threshold:
                    self._state = CircuitState.OPEN
                    logger.error("circuit_breaker.opened", name=self.name,
                                 failures=self._failures)
                    record_metric(f"circuit_breaker.{self.name}.opened")
            raise


# ── Singleton circuit breakers ────────────────────────────────────────────────
# Named generically since the active LLM provider is now configurable
# (see backend/services/llm_client.py) — this breaker wraps whichever
# provider is selected via LLM_PROVIDER, not Anthropic specifically.
llm_cb    = CircuitBreaker("llm_provider", failure_threshold=5, recovery_timeout=60.0)
chroma_cb = CircuitBreaker("chromadb",     failure_threshold=3, recovery_timeout=30.0)
