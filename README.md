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
# and set GEMINI_API_KEY=AIza...  (default provider, no cost)
pip install -r requirements.txt
uvicorn backend.main:app --reload --port 8000
# open http://localhost:8000
```

Needs Python 3.11+ and `ffmpeg`/`ffprobe` on PATH. Python 3.14 currently breaks on some dependency builds — stick to 3.11–3.13.

### Picking an LLM provider

Default is **Gemini** (`gemini-2.0-flash`), mainly because it has a real free tier — anyone cloning this should be able to run it without a paid API key. If you'd rather use Claude:

```bash
# In .env:
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=sk-ant-...
```

Both providers go through the same grounding constraints, citation format, and response schema — enforced in code, see [`docs/rag-architecture.md`](docs/rag-architecture.md#provider-abstraction-gemini-by-default).

## Tests

```bash
pytest tests/ -v
```

18 unit tests — chunker, all three eval metrics, rate limiter, cache, circuit breaker state transitions.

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
| `GET` | `/api/metrics` | Prometheus-format counters |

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
| `AUTH_MODE` | `none` | `none` / `api_key` / `jwt` — defined, not enforced by any route yet |
| `STORAGE_BACKEND` | `local` | `local` / `s3` — pipeline currently just writes to local disk |
| `CACHE_BACKEND` | `memory` | `memory` / `redis` — defined, not called from any router yet |
| `SENTRY_DSN` | — | Optional; enables error tracking if set |
| `APP_ENV` | `development` | `development` / `production` |

## Known gaps

- ChromaDB collections don't get cleaned up on job-TTL expiry. Job metadata is purged after `JOB_TTL_HOURS`, but the vector collection itself is orphaned, not deleted. ([details](docs/vector-database-workflow.md#cleanup-tied-to-job-ttl-not-automatic))
- Circuit breakers, caching, and auth exist in code but aren't wired into the live request path. ([breakdown](docs/infrastructure-architecture.md#what-s-implemented-but-not-currently-wired-into-the-live-request-path))
- No retry/fallback if Whisper produces a low-confidence transcript on `tiny`/`base`.
- No retrieval-quality metric (precision@k) in eval — only end-to-end answer quality.
- The Terraform config is a design, not a verified deployment — never applied against a live account.

## License

MIT
