# Vector Database Workflow

Implementation: [`backend/pipeline/indexer.py`](../backend/pipeline/indexer.py), [`backend/pipeline/chunker.py`](../backend/pipeline/chunker.py)

## Chunking strategy: fixed time windows, not semantic boundaries

Transcript chunks are built on **30-second windows with 5-second overlap**, not sentence or paragraph boundaries:

```python
# backend/pipeline/chunker.py
def chunk_transcript(segments, keyframes, window_sec=30, overlap_sec=5):
```

This was a deliberate choice between three alternatives, made explicit here because the reasoning is more valuable than the number itself:

| Strategy | Rejected because |
|---|---|
| Fixed word count | Splits mid-concept regardless of where a sentence or idea actually ends |
| Sentence boundaries | Loses the temporal structure that timestamp citations depend on — a chunk needs a clean `start_ts`/`end_ts` range |
| Semantic clustering (embedding-based segmentation) | Adds real complexity (a second embedding pass to decide chunk boundaries) for unclear benefit at this stage — deferred, not rejected outright |

**Why 5-second overlap**: a 30-second hard cutoff risks splitting a sentence — or a complete idea — exactly at the chunk boundary, which then shows up as a retrieval miss (neither chunk fully contains the answer). The overlap means content near a boundary appears in *both* adjacent chunks, increasing the odds that at least one retrieved chunk contains the complete relevant passage.

Each chunk is also paired with its temporally-nearest keyframe via `find_nearest_keyframe()`, so a chunk's metadata carries both a transcript window *and* a visual reference — this is what powers the "click a citation, see the slide" interaction in the frontend.

## Embedding model: `all-MiniLM-L6-v2`

```python
_embedder = SentenceTransformer("all-MiniLM-L6-v2")
```

A 384-dimension sentence-transformer, chosen for being fast and CPU-friendly rather than maximizing benchmark accuracy. For a project where the bottleneck is already Whisper transcription time, adding a slow embedding model would move the bottleneck without improving the user-facing experience. Loaded once as a process-level singleton (see [`infrastructure-architecture.md`](infrastructure-architecture.md#singletons)) so it isn't re-initialized per request.

## ChromaDB: per-job collections, not one shared index

```python
collection = client.create_collection(name=job_id, metadata={"hnsw:space": "cosine"})
```

Every processed lecture gets its **own ChromaDB collection**, keyed by `job_id`. This is the most consequential design decision in the indexing layer, and it has real tradeoffs:

**Why per-job, not one shared collection with a `job_id` metadata filter:**
- Retrieval never accidentally crosses lectures — there's no filter to forget, because there's nothing to filter
- A job's data has a clean lifecycle: `index_chunks()` calls `delete_collection()` first to handle reprocessing, and the whole collection is disposable when a job expires
- Simpler mental model for a single-lecture-at-a-time product

**What it costs:**
- No cross-lecture search (asking one question against a whole course's worth of lectures isn't possible without app-level fan-out across collections)
- Collection count grows unboundedly unless something prunes expired jobs (see below)

## Storage: persistent but not durable

```python
_chroma_client = chromadb.PersistentClient(path=settings.chroma_db_path)
```

`PersistentClient` writes to disk (`CHROMA_DB_PATH`, default `/tmp/lecturerag_chroma`) rather than running in-memory — so the index survives a process restart. But `/tmp` on most PaaS platforms (Render's free tier specifically) is **ephemeral**, wiped on redeploy or instance recycling. This is a known, accepted limitation for the current deployment target, not an oversight — see [`infrastructure-architecture.md`](infrastructure-architecture.md) for how the storage abstraction layer (`backend/services/storage.py`) is structured to make swapping to S3/R2-backed persistence a configuration change rather than a rewrite.

## Cleanup: tied to job TTL, not automatic

`backend/pipeline/indexer.py::delete_collection()` exists and is called when a job is explicitly reprocessed, but there is **no background sweep that calls it when a job's TTL (`JOB_TTL_HOURS`, default 2h) expires** in `job_store.py`. The in-memory job *metadata* gets purged on expiry (`JobStore._purge_expired()`), but the corresponding ChromaDB collection is currently orphaned, not deleted. This is a real gap, documented here rather than implied to be handled — see the issues list in the main README.

## Retrieval query path

```python
def query_chunks(job_id, question, n_results=5):
    query_embedding = embedder.encode([question])
    results = collection.query(query_embeddings=query_embedding, n_results=5, ...)
```

The question is embedded with the *same* model used for indexing (a correctness requirement easy to violate by accident if the embedding model is ever changed without re-indexing existing collections). ChromaDB returns documents, metadata, and cosine distances; distance is converted to a similarity score (`1.0 - distance`, floored at 0) and attached to each `TranscriptChunk` as `_score`, which downstream feeds both the citation display and the confidence calculation.
