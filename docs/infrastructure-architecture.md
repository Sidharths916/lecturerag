# Infrastructure Architecture

This document covers everything outside the RAG/ML pipeline itself: how the FastAPI app is structured for production, what's actually wired into the live request path vs. what's built but not yet connected, and the deployment/CI story.

## Process layout

```mermaid
flowchart TB
    subgraph Request Path
        REQ[Incoming Request] --> SEC[SecurityMiddleware<br/>WAF patterns, body size limits]
        SEC --> RATE[RateLimitMiddleware<br/>sliding window per IP]
        RATE --> RID[RequestIDMiddleware<br/>correlation ID injection]
        RID --> CORS[CORSMiddleware]
        CORS --> ROUTE[Routers: process / query / media / health]
    end

    subgraph Singletons - loaded once at startup
        WHISPER[faster-whisper model]
        EMBED[sentence-transformer model]
    end

    ROUTE --> WHISPER
    ROUTE --> EMBED
    ROUTE --> CHROMA[(ChromaDB<br/>per-job collections)]
    ROUTE --> CLAUDE[Anthropic API]

    style SEC fill:#fce8e6,stroke:#ea4335
    style RATE fill:#fce8e6,stroke:#ea4335
    style WHISPER fill:#fef7e0,stroke:#f9ab00
    style EMBED fill:#fef7e0,stroke:#f9ab00
```

Middleware order in [`backend/main.py`](../backend/main.py) (outermost runs first):

```python
app.add_middleware(SecurityMiddleware)             # WAF + body size limits
app.add_middleware(RateLimitMiddleware)            # sliding window rate limiting
app.add_middleware(RequestIDMiddleware)             # correlation IDs for log tracing
app.add_middleware(CORSMiddleware, **CORS_KWARGS)   # CORS
```

## Singletons

`faster-whisper` and the `sentence-transformers` embedder are both loaded **once at process startup**, in the FastAPI `lifespan` context manager:

```python
# backend/main.py
@asynccontextmanager
async def lifespan(app: FastAPI):
    from backend.pipeline.indexer import get_embedder
    get_embedder()
    from backend.pipeline.transcriber import load_whisper
    load_whisper(settings.whisper_model)
    yield
```

This matters concretely: loading a Whisper model takes real time (multiple seconds, more for larger models). Without the singleton pattern, that cost would be paid on *every request* rather than once at process start — the difference between a cold app and an app where the first real request after startup is already fast.

## What's implemented and live in the request path

| Layer | File | Status |
|---|---|---|
| **Auth & row-level ownership** | [`backend/services/auth.py`](../backend/services/auth.py), [`backend/router/process.py`](../backend/router/process.py), [`backend/router/query.py`](../backend/router/query.py), [`backend/router/media.py`](../backend/router/media.py) | **Live.** Every job-scoped route (`/status`, `/job/meta`, `/summary`, `/ask`, `/keyframe`) requires `get_identity()` and calls `assert_owns_job()` before returning data. `AUTH_MODE=none` gives a per-IP identity (not a real credential — see the docstring in `auth.py`); `AUTH_MODE=api_key` checks an `X-API-Key` header with a constant-time hash comparison. `AUTH_MODE=jwt` is intentionally **not implemented** — it returns 501 rather than accepting an unverified token, which a previous version of this file did via a `"dev."`-prefixed stub. See [`tests/test_pipeline.py`](../tests/test_pipeline.py) for regression tests covering this, including a direct test that the old fake-JWT acceptance no longer happens. |
| Rate limiting | [`backend/middleware/rate_limit.py`](../backend/middleware/rate_limit.py) | **Live** — sliding window counter, per-IP, per-endpoint-class (`submit`/`ask`/`status`/`default`), in-memory |
| Request correlation IDs | [`backend/middleware/request_id.py`](../backend/middleware/request_id.py) | **Live** — `X-Request-ID` header generated/propagated on every request |
| WAF / input sanitization | [`backend/middleware/security.py`](../backend/middleware/security.py) | **Live** — path traversal blocking, suspicious-pattern regex, JSON body size cap. **Known gap**: the traversal check is a literal `".."` substring match, bypassable via percent-encoding (`%2e%2e`) — tracked as a separate fix |
| CORS | [`backend/middleware/security.py`](../backend/middleware/security.py) | **Live** — locked to `ALLOWED_ORIGINS` env var in production |
| Liveness/readiness probes | [`backend/services/health.py`](../backend/services/health.py) | **Live** — `/api/health`, `/api/ready` (checks Whisper/embedder/ChromaDB/active-LLM-provider-key presence). Intentionally unauthenticated — these are standard infra health-check endpoints, meant to be hit by a load balancer/orchestrator without credentials |
| Prometheus metrics endpoint | [`backend/services/health.py`](../backend/services/health.py) | **Live**, and now gated behind `role == "admin"`. Since nothing currently grants admin role, this endpoint is presently unreachable by design — fail-closed rather than the previous fully-public behavior |
| Structured JSON logging | [`backend/services/observability.py`](../backend/services/observability.py) | **Live** — used in `main.py` startup/shutdown events |

## What's implemented but **not currently wired into the live request path**

Being explicit about this distinction is the point of this section — a file existing in the repo is not the same claim as a feature being active in production:

| Component | File | Status |
|---|---|---|
| Circuit breakers (`llm_cb`, `chroma_cb`) | [`backend/services/health.py`](../backend/services/health.py) | **Defined, not called.** `query.py` and `llm_client.py` call the active LLM provider and ChromaDB directly — no circuit breaker wraps either call today |
| Response caching (`InMemoryCache`/`RedisCache`) | [`backend/services/cache.py`](../backend/services/cache.py) | **Defined, not called.** No router currently calls `get_cache()` — summary/meta responses are recomputed on every request |
| S3/R2 storage backend | [`backend/services/storage.py`](../backend/services/storage.py) | **Defined, not used by the pipeline.** The actual video/keyframe pipeline writes directly to local disk (`TMP_DIR`); `storage.py`'s `LocalStorage`/`S3Storage` abstraction isn't called from `worker.py` or `extractor.py`. **Also known-broken if wired in as-is**: `LocalStorage._path()`'s traversal protection doesn't actually prevent `..` escapes — tracked as a separate fix, not yet applied since this code isn't live |
| Sentry error tracking | [`backend/services/observability.py`](../backend/services/observability.py) | **Conditionally live** — only initializes if `SENTRY_DSN` is set; otherwise a no-op |

This list exists so a reviewer doesn't have to grep the codebase to find the gap between "designed" and "load-bearing." All of these are real, working implementations — they're just not yet the path actual requests travel through.

## Deployment target

- **Application**: `Dockerfile` → Render (`render.yaml`), single web service
- **Reverse proxy**: [`infra/nginx/nginx.conf`](../infra/nginx/nginx.conf) — TLS termination, gzip, proxy-level caching for `/api/summary` and `/api/job` routes, an `upstream` block with `least_conn` (currently pointing at one backend; scaling out is adding more `server` lines)
- **Infrastructure as code**: [`infra/terraform/main.tf`](../infra/terraform/main.tf) — Render web service + Cloudflare R2 bucket + DNS, parameterized via `prod.tfvars` (gitignored; `prod.tfvars.example` is the template)

**Honest note on the Terraform**: it targets a Render + Cloudflare R2 setup but has not been applied against a real account as part of this repository's history — it's an infrastructure *design*, written to the same standard as the rest of the codebase, not a verified-working `terraform apply` log.

## CI/CD pipeline

[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) — five jobs:

1. **Lint** — `ruff check` + `ruff format --check` + `mypy --strict-optional`
2. **Test** — `pytest tests/` (18 unit tests covering chunking, ROUGE-L/faithfulness/relevancy metrics, rate limiting, caching, and circuit breaker state transitions — see [`tests/test_pipeline.py`](../tests/test_pipeline.py))
3. **Build frontend** — `vite build`, asserts no `.map` files ship (no source maps in production)
4. **Docker build & push** — to `ghcr.io`, gated on `main` branch
5. **Deploy** — triggers Render's deploy webhook
6. **Security scan** (parallel) — `pip-audit` for dependency CVEs, Trivy for filesystem/image scanning

## Environment configuration

All runtime configuration is environment-variable driven via `pydantic-settings` ([`backend/config.py`](../backend/config.py)) — no hardcoded values for secrets, model choices, or operational parameters. Full list in the main README's configuration table.
