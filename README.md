# LectureRAG

**A retrieval-augmented Q&A system over lecture video, with every answer cited to an exact timestamp.**

Upload a lecture (YouTube URL or file). LectureRAG transcribes it, extracts visual keyframes at scene changes, indexes the content in a vector database, generates a structured summary, and answers questions about the lecture — with each claim grounded to a specific `[MM:SS]` moment in the source video, not the model's general knowledge.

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

*(This is the simplified version for the README. The [actual execution order](docs/diagrams/pipeline-architecture.md#why-this-order-not-a-cleaner-one) transcribes before extracting keyframes, not after — see the linked diagram for why, and the full docs below for the reasoning behind every stage.)*

---

## Why this project exists

Most "chat with your video" demos either dump the entire transcript into a long context window (works until it doesn't scale) or retrieve content with no way to verify where an answer came from. LectureRAG was built to solve a narrower, more honest problem: **can a system answer questions about a lecture and make every claim independently checkable** — click a citation, see the moment in the video it came from?

The build also doubles as a deliberate exercise in *not* overclaiming. The documentation in [`docs/`](docs/) is written to distinguish, explicitly, between what's implemented and load-bearing in the live request path versus what's built but not yet wired in (e.g. circuit breakers and caching exist as real code, but aren't called from the request path yet — see [`docs/infrastructure-architecture.md`](docs/infrastructure-architecture.md) for the full list). The evaluation framework is similarly explicit that two of its three metrics are word-overlap heuristics, not LLM-graded scores (see [`docs/evaluation-framework.md`](docs/evaluation-framework.md)).

## What this demonstrates

| Area | Where to look |
|---|---|
| **RAG system design** — chunking strategy, embedding choice, grounding-constrained prompting, retrieval-confidence scoring | [`docs/rag-architecture.md`](docs/rag-architecture.md) |
| **Vector databases** — ChromaDB collection design, per-job isolation tradeoffs, persistence caveats | [`docs/vector-database-workflow.md`](docs/vector-database-workflow.md) |
| **FastAPI backend engineering** — middleware stack, async pipeline orchestration, singleton lifecycle management | [`backend/main.py`](backend/main.py), [`docs/infrastructure-architecture.md`](docs/infrastructure-architecture.md) |
| **LLM integration** — provider-agnostic abstraction (Gemini default, Claude optional) for both structured summarization and grounded Q&A, system-prompt-enforced output contracts | [`backend/services/llm_client.py`](backend/services/llm_client.py) |
| **Evaluation systems** — a real eval harness with a 50-question hand-written test set across 3 public lectures, honest about which metrics are heuristic vs. standard | [`docs/evaluation-framework.md`](docs/evaluation-framework.md) |
| **Production engineering** — Docker, Terraform, GitHub Actions CI/CD, nginx reverse proxy with caching/rate limiting, structured logging | [`docs/infrastructure-architecture.md`](docs/infrastructure-architecture.md) |

## Full documentation

| Doc | Covers |
|---|---|
| [`docs/diagrams/pipeline-architecture.md`](docs/diagrams/pipeline-architecture.md) | End-to-end Mermaid diagram, matching actual code execution order |
| [`docs/rag-architecture.md`](docs/rag-architecture.md) | Why RAG over long-context, the grounding constraint, confidence scoring |
| [`docs/transcription-pipeline.md`](docs/transcription-pipeline.md) | faster-whisper, VAD filtering, model-size tradeoffs |
| [`docs/vector-database-workflow.md`](docs/vector-database-workflow.md) | Chunking strategy, embedding model, ChromaDB collection design |
| [`docs/retrieval-process.md`](docs/retrieval-process.md) | Request-time Q&A sequence, what's wired in vs. defined-but-dormant |
| [`docs/evaluation-framework.md`](docs/evaluation-framework.md) | ROUGE-L (real) vs. faithfulness/relevancy (heuristic proxies) |
| [`docs/infrastructure-architecture.md`](docs/infrastructure-architecture.md) | Middleware, deployment, CI/CD, live-vs-dormant component map |

---

## Quick start

```bash
git clone https://github.com/Sidharths916/lecturerag
cd lecturerag
cp .env.example .env
# Edit .env — get a free Gemini key at https://aistudio.google.com/apikey
# and set GEMINI_API_KEY=AIza...  (this is the default provider, no cost)
pip install -r requirements.txt
uvicorn backend.main:app --reload --port 8000
# open http://localhost:8000
```

Requires Python 3.11+ and `ffmpeg`/`ffprobe` on PATH. (Python 3.14 will currently fail to build some dependencies from source — 3.11–3.13 is the tested range.)

### Choosing an LLM provider

The default is **Gemini** (`gemini-2.0-flash`), specifically because it has a genuine free tier — this project should be runnable by anyone who clones it, not just people with a paid Claude API key. If you do have a Claude key and prefer it:

```bash
# In .env:
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=sk-ant-...
```

Both providers are held to the same grounding constraints, citation format, and response schema — see [`docs/rag-architecture.md`](docs/rag-architecture.md#provider-abstraction-gemini-by-default) for how that's enforced in code, not just in this README.

## Run tests

```bash
pytest tests/ -v
```

18 unit tests covering the chunker, all three eval metrics, the rate limiter, the cache, and circuit breaker state transitions.

## Run the evaluation suite

```bash
# Full suite — 3 lectures, 50 questions (costs real API calls — free under Gemini's free tier, billed under Claude)
python -m eval.run_evals --base-url http://localhost:8000

# Smoke test — 1 lecture only
python -m eval.run_evals --base-url http://localhost:8000 --max-lectures 1
```

Results write to `eval/results/summary.json`. **As of this snapshot, the suite has not yet been run against a live deployment** — the results file is a real placeholder (`n: 0`), not fabricated numbers. See [`docs/evaluation-framework.md`](docs/evaluation-framework.md) for exactly what each metric measures.

---

## API surface

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/process` | Submit a YouTube URL or upload a video file |
| `GET` | `/api/status/{job_id}` | Poll processing stage + progress |
| `GET` | `/api/job/{job_id}/meta` | Title, duration, source URL |
| `GET` | `/api/summary/{job_id}` | Structured, timestamped summary |
| `POST` | `/api/ask/{job_id}` | Ask a question, get a cited answer |
| `GET` | `/api/keyframe/{job_id}/{ts}` | Nearest keyframe image to a timestamp |
| `GET` | `/api/health` | Liveness probe |
| `GET` | `/api/ready` | Readiness probe (checks Whisper/embedder/ChromaDB/API key) |
| `GET` | `/api/metrics` | Prometheus-format internal counters |

Interactive docs at `/api/docs` once running.

## Stack

`FastAPI` · `faster-whisper` · `OpenCV` · `sentence-transformers` · `ChromaDB` · `Google Gemini` (default) / `Anthropic Claude` (optional) · `yt-dlp` · `Docker` · `Terraform` · `GitHub Actions` · `nginx`

## Configuration

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | `gemini` / `anthropic` — see [Choosing an LLM provider](#choosing-an-llm-provider) |
| `GEMINI_API_KEY` | — | **Required if `LLM_PROVIDER=gemini`** (the default). Free tier: aistudio.google.com/apikey |
| `ANTHROPIC_API_KEY` | — | Required only if `LLM_PROVIDER=anthropic` |
| `WHISPER_MODEL` | `base` | `tiny` / `base` / `small` |
| `CHUNK_WINDOW_SEC` | `30` | Transcript chunk size for indexing |
| `CHUNK_OVERLAP_SEC` | `5` | Overlap between adjacent chunks |
| `KEYFRAME_THRESHOLD` | `0.3` | Bhattacharyya distance threshold for scene-change detection |
| `JOB_TTL_HOURS` | `2` | In-memory job metadata lifetime |
| `AUTH_MODE` | `none` | `none` / `api_key` / `jwt` — *defined but not currently enforced by any route, see infra docs* |
| `STORAGE_BACKEND` | `local` | `local` / `s3` — *defined but the pipeline currently writes directly to local disk* |
| `CACHE_BACKEND` | `memory` | `memory` / `redis` — *defined but not currently called from any router* |
| `SENTRY_DSN` | — | Optional; enables error tracking if set |
| `APP_ENV` | `development` | `development` / `production` |

## Known gaps

Listed here directly rather than left for a reviewer to find:

- **ChromaDB collections aren't cleaned up on job-TTL expiry.** Job *metadata* is purged after `JOB_TTL_HOURS`, but the corresponding vector collection is currently orphaned, not deleted — see [`docs/vector-database-workflow.md`](docs/vector-database-workflow.md#cleanup-tied-to-job-ttl-not-automatic).
- **Circuit breakers, caching, and auth are implemented but not wired into the live request path.** Full breakdown in [`docs/infrastructure-architecture.md`](docs/infrastructure-architecture.md#what-s-implemented-but-not-currently-wired-into-the-live-request-path).
- **No retry/fallback if Whisper produces a low-confidence transcript** on the `tiny`/`base` models.
- **No retrieval-quality metric** in the eval suite (e.g. precision@k) — only end-to-end answer quality is measured.
- **The Terraform configuration is a design, not a verified deployment** — it has not been applied against a live account as part of this repo's history.

## License

MIT
