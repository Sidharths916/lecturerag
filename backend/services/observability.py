"""
Layer 12 — Error Tracking & Logs.

Structured JSON logging  → ships to Datadog / Logtail / CloudWatch.
Sentry SDK               → exception tracking with context.
Custom metrics           → counters for jobs, latency, errors.

Usage:
  from backend.services.observability import logger, track_error, record_metric

  logger.info("job.started", job_id=job_id, url=url)
  track_error(exc, context={"job_id": job_id})
  record_metric("job.completed", 1, tags={"stage": "summarizing"})
"""

import json
import logging
import os
import sys
import time
import traceback
from typing import Any

# ── Sentry (optional) ─────────────────────────────────────────────────────────
_SENTRY_DSN = os.environ.get("SENTRY_DSN", "")
_sentry_ready = False

if _SENTRY_DSN:
    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration

        sentry_sdk.init(
            dsn=_SENTRY_DSN,
            integrations=[FastApiIntegration(), StarletteIntegration()],
            traces_sample_rate=0.1,      # 10% of requests traced
            profiles_sample_rate=0.05,
            environment=os.environ.get("APP_ENV", "development"),
            release=os.environ.get("GIT_SHA", "unknown"),
            send_default_pii=False,       # GDPR — no PII in Sentry
        )
        _sentry_ready = True
    except ImportError:
        pass


# ── Structured JSON logger ────────────────────────────────────────────────────

class StructuredLogger:
    """
    Wraps Python's logging with structured JSON output.
    Every call emits a single JSON line — easy to ingest in Datadog / Logtail.
    """

    def __init__(self, name: str):
        self._log = logging.getLogger(name)
        if not self._log.handlers:
            handler = logging.StreamHandler(sys.stdout)
            handler.setFormatter(_JsonFormatter())
            self._log.addHandler(handler)
            self._log.setLevel(
                logging.DEBUG if os.environ.get("APP_ENV") != "production" else logging.INFO
            )
            self._log.propagate = False

    def _emit(self, level: str, event: str, **kwargs):
        record = {
            "ts":    time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "level": level,
            "event": event,
            **kwargs,
        }
        fn = getattr(self._log, level, self._log.info)
        fn(json.dumps(record))

    def debug(self, event: str, **kw):   self._emit("debug",   event, **kw)
    def info(self, event: str, **kw):    self._emit("info",    event, **kw)
    def warning(self, event: str, **kw): self._emit("warning", event, **kw)
    def error(self, event: str, **kw):   self._emit("error",   event, **kw)


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return record.getMessage()


logger = StructuredLogger("lecturerag")


# ── Error tracking ────────────────────────────────────────────────────────────

def track_error(exc: Exception, context: dict[str, Any] | None = None) -> None:
    """
    Send exception to Sentry (if configured) and log it locally.
    Never raises — error tracking must not break the request path.
    """
    ctx = context or {}
    logger.error(
        "unhandled_exception",
        exc_type=type(exc).__name__,
        exc_msg=str(exc),
        traceback=traceback.format_exc(),
        **ctx,
    )
    if _sentry_ready:
        try:
            import sentry_sdk
            with sentry_sdk.push_scope() as scope:
                for k, v in ctx.items():
                    scope.set_extra(k, v)
                sentry_sdk.capture_exception(exc)
        except Exception:
            pass   # observability failures are silent


# ── Lightweight metrics ───────────────────────────────────────────────────────

_counters: dict[str, float] = {}

def record_metric(name: str, value: float = 1.0, tags: dict | None = None) -> None:
    """
    Emit a structured metric log line.
    In production, ship to Datadog StatsD / CloudWatch by replacing this body.
    """
    tag_str = ",".join(f"{k}={v}" for k, v in (tags or {}).items())
    logger.info("metric", metric=name, value=value, tags=tag_str)
    _counters[name] = _counters.get(name, 0.0) + value


# ── Request timing context manager ───────────────────────────────────────────

class timed:
    """
    Usage:
      with timed("pipeline.transcribe", job_id=job_id):
          ...
    Logs duration in ms on exit; records to Sentry performance if active.
    """
    def __init__(self, operation: str, **ctx):
        self.op  = operation
        self.ctx = ctx
        self._t0 = 0.0

    def __enter__(self):
        self._t0 = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        ms = (time.perf_counter() - self._t0) * 1000
        logger.info("timing", operation=self.op, duration_ms=round(ms, 2), **self.ctx)
        record_metric(f"{self.op}.duration_ms", ms)
        if exc_val is not None:
            track_error(exc_val, context={"operation": self.op, **self.ctx})
        return False   # don't suppress exceptions
