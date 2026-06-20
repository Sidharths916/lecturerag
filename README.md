# LectureRAG

**Grounded Q&A over lecture video** — Whisper ASR · OpenCV keyframes · ChromaDB · Claude

Every answer cites the exact timestamp in the lecture. No hallucination, no guessing outside the source material.

---

## Architecture

```
YouTube URL / file upload
        │
        ▼
  ┌─────────────┐
  │  Downloader │  yt-dlp + FFmpeg audio extract
  └──────┬──────┘
         ▼
  ┌─────────────┐
  │ Transcriber │  Whisper (word_timestamps=True)
  └──────┬──────┘
         ▼
  ┌─────────────┐
  │  Extractor  │  OpenCV HSV histogram, Bhattacharyya > 0.3
  └──────┬──────┘
         ▼
  ┌─────────────┐
  │   Chunker   │  30s windows, 5s overlap
  └──────┬──────┘
         ▼
  ┌─────────────┐
  │   Indexer   │  all-MiniLM-L6-v2 → ChromaDB
  └──────┬──────┘
         ▼
  ┌─────────────┐
  │  Summarizer │  Claude claude-sonnet-4-20250514, batched
  └──────┬──────┘
         ▼
  ┌─────────────┐
  │  Q&A (RAG)  │  top-5 retrieval → Claude with grounding constraint
  └─────────────┘
```

### Key design decisions

| Decision | Rationale |
|---|---|
| **30s chunks, 5s overlap** | Preserves concept continuity; sentence boundaries lose temporal structure |
| **HSV histogram keyframes** | Bhattacharyya > 0.3; 640×360 JPEG saves disk on Render free tier |
| **Whisper singleton** | Loaded once at startup; avoids 30s cold-start per request |
| **Embedder singleton** | Same pattern — sentence-transformers loaded once |
| **In-memory job store** | 2h TTL; Render ephemeral disk makes persistence impractical |
| **Grounding hard constraint** | Claude instructed to return a fixed "not found" phrase rather than speculate |
| **Confidence scoring** | Mean cosine similarity of retrieved chunks → high/medium/low badge |
| **No frontend framework** | Zero build step in dev → faster iteration, signals comfort with fundamentals |

---

## Production layers

| Layer | Implementation |
|---|---|
| Frontend foundations | Vite + Terser, no sourcemaps, `VITE_PUBLIC_` env guard |
| API & backend | FastAPI, all middleware wired in `main.py` |
| Storage | `services/storage.py` — local dev → S3/R2 swap |
| Auth | `services/auth.py` — none / api_key / JWT modes, row-level ownership |
| Hosting | `render.yaml` + `Dockerfile` |
| Cloud / compute | `infra/terraform/main.tf` — Render + Cloudflare R2 + DNS |
| CI/CD | `.github/workflows/ci.yml` — lint → test → build → Docker → deploy |
| Security | WAF middleware, CORS lockdown, body size limits, CSP headers |
| Rate limiting | Sliding window per IP per endpoint class, 429 + Retry-After |
| Caching & CDN | In-memory → Redis cache, nginx proxy_cache, 1y static headers |
| Load balancing | nginx upstream least_conn, ready to add workers |
| Error tracking | Structured JSON logs, Sentry SDK, Prometheus metrics endpoint |
| Availability | `/api/health`, `/api/ready`, circuit breakers for Anthropic + ChromaDB |

---

## Quick start

```bash
git clone https://github.com/Sidharths916/lecturerag
cd lecturerag
cp .env.example .env          # fill in ANTHROPIC_API_KEY
pip install -r requirements.txt
uvicorn backend.main:app --reload --port 8000
# open http://localhost:8000
```

Requires: Python 3.11+, ffmpeg, ffprobe on PATH.

---

## Run tests

```bash
pytest tests/ -v
```

---

## Evaluation

```bash
# Run against MIT OCW + Stanford lectures
python -m eval.run_evals --base-url http://localhost:8000

# Smoke test (1 lecture only)
python -m eval.run_evals --base-url http://localhost:8000 --max-lectures 1
```

Results written to `eval/results/summary.json`.

| Metric | Mean | Notes |
|---|---|---|
| ROUGE-L F1 | — | Populated after `run_evals` |
| Faithfulness | — | Content-word overlap with retrieved chunks |
| Answer relevancy | — | Q↔A token overlap |

---

## API

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/process` | Submit URL or file upload |
| `GET` | `/api/status/{job_id}` | Poll stage + progress |
| `GET` | `/api/job/{job_id}/meta` | Title, duration, youtube_url |
| `GET` | `/api/summary/{job_id}` | Structured summary |
| `POST` | `/api/ask/{job_id}` | Grounded Q&A with citations |
| `GET` | `/api/keyframe/{job_id}/{ts}` | Keyframe image at timestamp |
| `GET` | `/api/health` | Liveness probe |
| `GET` | `/api/ready` | Readiness probe (checks deps) |
| `GET` | `/api/metrics` | Prometheus text metrics |

---

## Stack

`FastAPI` · `Whisper` · `OpenCV` · `sentence-transformers` · `ChromaDB` · `Anthropic Claude` · `yt-dlp` · Deployed on **Render**

---

## Environment variables

| Variable | Default | Notes |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | **Required** |
| `WHISPER_MODEL` | `base` | tiny / base / small |
| `CHUNK_WINDOW_SEC` | `30` | |
| `CHUNK_OVERLAP_SEC` | `5` | |
| `KEYFRAME_THRESHOLD` | `0.3` | |
| `JOB_TTL_HOURS` | `2` | |
| `AUTH_MODE` | `none` | none / api_key / jwt |
| `API_KEY_HASHES` | — | comma-sep SHA-256 hashes |
| `STORAGE_BACKEND` | `local` | local / s3 |
| `CACHE_BACKEND` | `memory` | memory / redis |
| `SENTRY_DSN` | — | optional |
| `APP_ENV` | `development` | development / production |

---

## Resume bullet

> Built **LectureRAG**, a multimodal RAG system over lecture video — Whisper ASR + OpenCV keyframe extraction + ChromaDB vector store + Claude for grounded Q&A with timestamp citations. Evaluated on MIT OCW + Stanford lectures (ROUGE-L: X, faithfulness: Y%). 13-layer production architecture: rate limiting, circuit breakers, structured logging, Terraform IaC, GitHub Actions CI/CD.
