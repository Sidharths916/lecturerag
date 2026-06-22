# LectureRAG

**RAG over lecture video — every answer cited to a timestamp.**

Give it a lecture (YouTube URL or a file upload). It transcribes the audio, pulls keyframes at scene changes, indexes everything in a vector DB, generates a summary, and answers questions about the content — with each claim pointing back to a `[MM:SS]` moment in the source video instead of the model just riffing from its own knowledge.

```mermaid
flowchart LR
    A[Lecture Video] --> B[Whisper<br/>Transcription]
    B --> C[Keyframe<br/>Extraction]
    C --> D[Embeddings]
    D --> E[(ChromaDB)]
    E --> F[Retrieval]
    F --> G[LLM Provider<br/>Gemini default]
    G --> H[Cited Answer]

    style A fill:#e8f0fe,stroke:#4285f4
    style E fill:#e6f4ea,stroke:#34a853
    style G fill:#fce8e6,stroke:#ea4335
    style H fill:#e8f0fe,stroke:#4285f4
```

*(Simplified for the README — the [actual pipeline](docs/diagrams/pipeline-architecture.md#why-this-order-not-a-cleaner-one) transcribes before extracting keyframes, not after. See the linked diagram for why.)*

---

## Why

Most "chat with your video" demos either stuff the whole transcript into a long context window (fine until it isn't) or do retrieval with no way to check where an answer actually came from. The thing I wanted to get right here: every answer should be checkable — click a citation, land on the moment in the video it's grounded in.

Docs in [`docs/`](docs/) try to be specific about what's actually live vs. what's built but not wired in yet — e.g. circuit breakers and caching exist as real code but aren't called from the request path (see [`docs/infrastructure-architecture.md`](docs/infrastructure-architecture.md)). Same with eval: two of the three metrics are word-overlap heuristics, not LLM-graded scores ([`docs/evaluation-framework.md`](docs/evaluation-framework.md)).

## What's in here

| Area | Where to look |
|---|---|
| RAG design — chunking, embeddings, grounding-constrained prompting, retrieval-confidence scoring | [`docs/rag-architecture.md`](docs/rag-architecture.md) |
| Vector DB — ChromaDB collection design, per-job isolation, persistence caveats | [`docs/vector-database-workflow.md`](docs/vector-database-workflow.md) |
| FastAPI backend — middleware stack, async pipeline orchestration, singleton lifecycle | [`backend/main.py`](backend/main.py), [`docs/infrastructure-architecture.md`](docs/infrastructure-architecture.md) |
| LLM integration — provider-agnostic layer (Gemini default, Claude optional), enforced output schema | [`backend/services/llm_client.py`](backend/services/llm_client.py) |
| Eval — 50 hand-written questions across 3 public lectures | [`docs/evaluation-framework.md`](docs/evaluation-framework.md) |
| Infra — Docker, Terraform, GitHub Actions, nginx reverse proxy with caching/rate limiting | [`docs/infrastructure-architecture.md`](docs/infrastructure-architecture.md) |

## Docs

| Doc | Covers |
|---|---|
| [`docs/diagrams/pipeline-architecture.md`](docs/diagrams/pipeline-architecture.md) | Full pipeline diagram, matches actual execution order |
| [`docs/rag-architecture.md`](docs/rag-architecture.md) | Why RAG over long-context, grounding constraint, confidence scoring |
| [`docs/transcription-pipeline.md`](docs/transcription-pipeline.md) | faster-whisper, VAD filtering, model-size tradeoffs |
| [`docs/vector-database-workflow.md`](docs/vector-database-workflow.md) | Chunking strategy, embedding model, ChromaDB collection design |
| [`docs/retrieval-process.md`](docs/retrieval-process.md) | Request-time Q&A flow, what's wired in vs. dormant |
| [`docs/evaluation-framework.md`](docs/evaluation-framework.md) | ROUGE-L (real) vs. faithfulness/relevancy (heuristic) |
| [`docs/infrastructure-architecture.md`](docs/infrastructure-architecture.md) | Middleware, deployment, CI/CD, live-vs-dormant map |

---

## Quick start

```bash
git clone https://github.com/Sidharths916/lecturerag
cd lecturerag
cp .env.example .env
# Edit .env — get a free Gemini key at https://aistudio.google.com/apikey
# and set GEMINI_API_KEY=AIza...  (this is the default provider, no cost)
pip install --require-hashes -r requirements.txt
uvicorn backend.main:app --reload --port 8000
# open http://localhost:8000
```

Needs Python 3.11+ and `ffmpeg`/`ffprobe` on PATH. Python 3.14 currently breaks on some dependency builds — stick to 3.11–3.13.

### Why `--require-hashes`

`requirements.txt` is hash-pinned — every direct and transitive dependency (160 packages) is locked to an exact version and SHA-256 hash, generated with `pip-compile --generate-hashes`. `pip install --require-hashes` refuses to install anything whose downloaded bytes don't match, even if a malicious actor publishes a new release under an existing version number or a mirror serves tampered content. Given the ongoing Shai-Hulud-family supply-chain campaigns against PyPI (active as of mid-2026 — see [npm/PyPI threat tracking](https://socket.dev) for current status), this is treated as a baseline, not optional hardening.

**Install size note**: this pulls in ~6-8GB on disk, mostly `torch` and its bundled CUDA libraries — a transitive dependency of `sentence-transformers` for the embedding model. None of this project's deployment targets have a GPU; PyTorch unfortunately no longer ships a separate CPU-only wheel for current Linux releases (verified directly while building this pin — see `requirements.in`'s header comment), so this is accepted as a known cost rather than something fixable with a different version pin alone.

To add or upgrade a dependency, edit `requirements.in` (the unpinned source file) and regenerate:

```bash
pip install pip-tools
pip-compile --allow-unsafe --generate-hashes requirements.in
```

Don't hand-edit `requirements.txt` directly — it's a generated artifact.

### Choosing an LLM provider

Default is **Gemini** (`gemini-2.0-flash`), mainly because it has a real free tier — anyone cloning this should be able to run it without a paid API key. If you'd rather use Claude:

```bash
# In .env:
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=sk-ant-...
```

Both providers go through the same grounding constraints, citation format, and response schema — enforced in code, see [`docs/rag-architecture.md`](docs/rag-architecture.md#provider-abstraction-gemini-by-default).

### Auth & row-level ownership

Every job-scoped route (`/api/status`, `/api/job/.../meta`, `/api/summary`, `/api/ask`, `/api/keyframe`) requires an identity and checks that the caller actually owns the `job_id` they're requesting — a different caller gets `404`, not `403`, so a guessed/observed job UUID can't be used to confirm whether a job exists.

Two modes, set via `AUTH_MODE`:

```bash
# Default — every caller gets a stable identity derived from their IP.
# This is NOT a real credential (an IP is not a secret and is trivially
# shared/spoofed); it exists so a single-user/demo deployment still gets
# job isolation without requiring key setup.
AUTH_MODE=none

# Recommended for anything beyond local/demo use.
AUTH_MODE=api_key
API_KEY_HASHES=<sha256-hex-of-your-key>,<sha256-hex-of-another-key>
```

`AUTH_MODE=jwt` is deliberately not implemented — it returns `501`, not a silently-accepted token. A previous version of this code had a stub that accepted any bearer token starting with `"dev."` with zero signature verification; that was a real vulnerability (found in a security audit, fixed by removing the stub entirely rather than leaving it in place "for now"). Real JWT support needs a configured JWKS source from an actual identity provider, which this project doesn't yet integrate.

## Run tests

```bash
pytest tests/ -v
```

27 unit tests — chunker, eval metrics, rate limiter, cache, circuit breaker state transitions, auth/ownership regression tests.

## Eval suite

```bash
# Full run — 3 lectures, 50 questions (real API calls — free on Gemini, billed on Claude)
python -m eval.run_evals --base-url http://localhost:8000

# Smoke test — 1 lecture
python -m eval.run_evals --base-url http://localhost:8000 --max-lectures 1
```

Writes to `eval/results/summary.json`. Hasn't been run against a live deployment yet, so that file currently sits at `n: 0` — not faked numbers, just not run. Details on what each metric measures are in [`docs/evaluation-framework.md`](docs/evaluation-framework.md).

---

## API

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/process` | Submit a YouTube URL or upload a video file |
| `GET` | `/api/status/{job_id}` | Poll processing stage + progress |
| `GET` | `/api/job/{job_id}/meta` | Title, duration, source URL |
| `GET` | `/api/summary/{job_id}` | Structured, timestamped summary |
| `POST` | `/api/ask/{job_id}` | Ask a question, get a cited answer |
| `GET` | `/api/keyframe/{job_id}/{ts}` | Nearest keyframe image to a timestamp |
| `GET` | `/api/health` | Liveness probe |
| `GET` | `/api/ready` | Readiness probe (Whisper/embedder/ChromaDB/API key) |
| `GET` | `/api/metrics` | Prometheus-format counters (admin only) |

Interactive docs at `/api/docs` once it's running.

## Stack

`FastAPI` · `faster-whisper` · `OpenCV` · `sentence-transformers` · `ChromaDB` · `Google Gemini` (default) / `Anthropic Claude` (optional) · `yt-dlp` · `Docker` · `Terraform` · `GitHub Actions` · `nginx`

## Config

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | `gemini` / `anthropic` |
| `GEMINI_API_KEY` | — | Required if `LLM_PROVIDER=gemini` (default). Free tier: aistudio.google.com/apikey |
| `ANTHROPIC_API_KEY` | — | Required only if `LLM_PROVIDER=anthropic` |
| `WHISPER_MODEL` | `base` | `tiny` / `base` / `small` |
| `CHUNK_WINDOW_SEC` | `30` | Transcript chunk size for indexing |
| `CHUNK_OVERLAP_SEC` | `5` | Overlap between adjacent chunks |
| `KEYFRAME_THRESHOLD` | `0.3` | Bhattacharyya distance threshold for scene-change detection |
| `JOB_TTL_HOURS` | `2` | In-memory job metadata lifetime |
| `AUTH_MODE` | `none` | `none` / `api_key`. **Live and enforced** on every job-scoped route — see [Auth & row-level ownership](#auth--row-level-ownership). `jwt` deliberately returns 501 (not implemented) rather than accepting an unverified token |
| `API_KEY_HASHES` | — | Comma-separated SHA-256 hashes, required if `AUTH_MODE=api_key`. Generate: `python -c "import hashlib; print(hashlib.sha256(b'mykey').hexdigest())"` |
| `STORAGE_BACKEND` | `local` | `local` / `s3` — pipeline currently writes directly to local disk |
| `CACHE_BACKEND` | `memory` | `memory` / `redis` — defined, not called from any router yet |
| `SENTRY_DSN` | — | Optional; enables error tracking if set |
| `APP_ENV` | `development` | `development` / `production` |

## Known gaps

- **ChromaDB collections aren't cleaned up on job-TTL expiry.** Job *metadata* is purged after `JOB_TTL_HOURS`, but the corresponding vector collection is currently orphaned, not deleted — see [`docs/vector-database-workflow.md`](docs/vector-database-workflow.md#cleanup-tied-to-job-ttl-not-automatic).
- **Circuit breakers and caching are implemented but not wired into the live request path.** (Auth *is* wired in as of this version — see [Auth & row-level ownership](#auth--row-level-ownership).) Full breakdown in [`docs/infrastructure-architecture.md`](docs/infrastructure-architecture.md#what-s-implemented-but-not-currently-wired-into-the-live-request-path).
- **Path traversal in `media.py`/`process.py` is not yet fixed.** `job_id` and uploaded `filename` aren't validated before being used in filesystem paths. Tracked as a queued fix; the ownership check added in this version closes who-can-reach-a-job, not what-a-job-id-string-can-do once you're allowed to ask for it.
- **SSRF in the URL-download path is not yet fixed.** User-supplied URLs go to `yt-dlp` with no host/scheme allowlist — a request could target an internal-network address.
- **No retry/fallback if Whisper produces a low-confidence transcript** on the `tiny`/`base` models.
- **No retrieval-quality metric** in the eval suite (e.g. precision@k) — only end-to-end answer quality is measured.
- **The Terraform configuration is a design, not a verified deployment** — it has not been applied against a live account as part of this repo's history.
- **No security headers on the actual Render deployment.** `infra/nginx/security_headers.conf` exists and is correctly wired into `nginx.conf`, but the documented Render deploy path (`render.yaml` → `Dockerfile` → bare `uvicorn`) never runs nginx, so the headers aren't present in the primary deployment target as shipped.
- **Container runs as root, no digest pin on the base image.** `Dockerfile` has no `USER` directive and `FROM python:3.11-slim` uses a mutable tag, not a SHA-pinned digest.

## License

MIT
