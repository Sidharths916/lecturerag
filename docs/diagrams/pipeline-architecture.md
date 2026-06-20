# Pipeline Architecture

This diagram reflects the **actual execution order** in [`backend/worker.py`](../../backend/worker.py), not an idealized version. Keyframe extraction runs *after* transcription, not before — OpenCV scans the full video for scene changes independently of the audio track, so the two could theoretically run in parallel, but the current implementation is sequential.

## End-to-end flow

```mermaid
flowchart TD
    A[Lecture Video<br/>YouTube URL or file upload] --> B[Downloader<br/>yt-dlp + ffmpeg]
    B --> C[Audio Extraction<br/>ffmpeg → 16kHz mono WAV]
    C --> D[Transcription<br/>faster-whisper, word-level timestamps]
    B --> E[Keyframe Extraction<br/>OpenCV HSV histogram diff]
    D --> F[Chunking<br/>30s windows, 5s overlap]
    E --> F
    F --> G[Embedding<br/>sentence-transformers all-MiniLM-L6-v2]
    G --> H[(ChromaDB<br/>persistent vector store)]
    H --> I[Retrieval<br/>cosine similarity, top-5]
    I --> J[LLM Provider<br/>Gemini default · Claude optional<br/>grounded answer generation]
    J --> K[Answer + Timestamp Citations<br/>+ confidence score]

    style A fill:#e8f0fe,stroke:#4285f4
    style D fill:#fef7e0,stroke:#f9ab00
    style E fill:#fef7e0,stroke:#f9ab00
    style H fill:#e6f4ea,stroke:#34a853
    style J fill:#fce8e6,stroke:#ea4335
    style K fill:#e8f0fe,stroke:#4285f4
```

## Stage-by-stage breakdown

| # | Stage | Module | What happens |
|---|-------|--------|---------------|
| 1 | **Download** | [`pipeline/downloader.py`](../../backend/pipeline/downloader.py) | `yt-dlp` fetches the source video; metadata (title, duration) is captured for display |
| 2 | **Audio extraction** | [`pipeline/downloader.py`](../../backend/pipeline/downloader.py) | `ffmpeg` extracts a 16kHz mono WAV — the format Whisper expects |
| 3 | **Transcription** | [`pipeline/transcriber.py`](../../backend/pipeline/transcriber.py) | `faster-whisper` (CTranslate2 backend) transcribes with word-level timestamps and voice-activity-detection filtering |
| 4 | **Keyframe extraction** | [`pipeline/extractor.py`](../../backend/pipeline/extractor.py) | OpenCV samples frames every ~0.5s, computes HSV histograms, and saves a frame whenever the Bhattacharyya distance from the previous saved frame exceeds a threshold (scene-change detection) |
| 5 | **Chunking** | [`pipeline/chunker.py`](../../backend/pipeline/chunker.py) | Transcript segments are grouped into 30-second windows with 5-second overlap; each chunk is paired with its temporally-nearest keyframe |
| 6 | **Embedding + indexing** | [`pipeline/indexer.py`](../../backend/pipeline/indexer.py) | Each chunk is embedded with `all-MiniLM-L6-v2` and written to a **per-job ChromaDB collection** with cosine similarity space |
| 7 | **Retrieval** | [`pipeline/indexer.py`](../../backend/pipeline/indexer.py) `query_chunks()` | A question is embedded with the same model; ChromaDB returns the top-5 nearest chunks by cosine distance |
| 8 | **Answer generation** | [`services/llm_client.py`](../../backend/services/llm_client.py) `ask_question()` | Retrieved chunks are formatted with `[MM:SS]` prefixes and passed to the active LLM provider (Gemini by default, Claude optionally — see [`rag-architecture.md`](../rag-architecture.md#provider-abstraction-gemini-by-default)) under a system prompt that forbids speculation beyond the provided context |
| 9 | **Summarization** | [`services/llm_client.py`](../../backend/services/llm_client.py) `summarize_chunks()` | Runs once per job after indexing — batches transcript chunks (12 at a time) into a structured, timestamped section-by-section summary |

## Why this order, not a "cleaner" one

A reasonable diagram might put keyframe extraction *before* transcription, since visually it feels like the first thing you'd do with a video. The actual code transcribes first because:

- Whisper failure (e.g. silent/corrupted audio) should abort the job early, before spending time on keyframe extraction
- The two stages don't depend on each other's output, so ordering is a cost/fail-fast tradeoff, not a data dependency
- Chunking is the first stage that needs *both* outputs — it's the join point

This kind of "why" is intentionally documented rather than left implicit, because it's the difference between a diagram you copied and one you understand.
