# Retrieval Process

Implementation: [`backend/router/query.py`](../backend/router/query.py), [`backend/pipeline/indexer.py::query_chunks()`](../backend/pipeline/indexer.py), [`backend/services/llm_client.py::ask_question()`](../backend/services/llm_client.py)

This document covers the **request-time path** — what happens between a user submitting a question and receiving a cited answer. (Indexing — how content gets *into* the vector store in the first place — is covered in [`vector-database-workflow.md`](vector-database-workflow.md).)

## Request flow

```mermaid
sequenceDiagram
    participant U as User
    participant API as POST /api/ask/{job_id}
    participant Store as JobStore
    participant Idx as ChromaDB
    participant LLM as LLM Provider<br/>(Gemini default)

    U->>API: question
    API->>Store: get job state
    Store-->>API: state.stage == "ready"?
    API->>Idx: query_chunks(job_id, question, n=5)
    Idx->>Idx: embed question (all-MiniLM-L6-v2)
    Idx->>Idx: cosine search, top-5
    Idx-->>API: chunks + similarity scores
    API->>LLM: ask_question(question, chunks)
    LLM->>LLM: format chunks as [MM:SS] context
    LLM->>LLM: active provider with grounding-constrained prompt
    LLM-->>API: answer + citations + confidence
    API-->>U: AskResponse
```

## Step-by-step

### 1. Job readiness gate

```python
# backend/router/query.py
if state.stage != "ready":
    raise HTTPException(status_code=400, detail="Not ready yet.")
```

Retrieval is only possible once a job has fully completed indexing — there's no partial-retrieval mode against an in-progress job. This is a simplicity tradeoff: it avoids the complexity of querying a ChromaDB collection that might still be receiving writes.

### 2. Top-5, fixed `k`

```python
context_chunks = query_chunks(job_id, request.question, n_results=5)
```

`n_results=5` is hardcoded at the call site, not configurable per-request. There's no dynamic `k` based on question complexity or lecture length — every question retrieves exactly 5 chunks (or fewer, if the collection has fewer than 5 total chunks — `query_chunks()` clamps to `collection.count()`).

### 3. No chunks → fail loud, not silent

```python
if not context_chunks:
    raise HTTPException(status_code=500, detail="No indexed content found.")
```

If retrieval returns nothing (e.g. an empty or corrupted collection), the API returns a 500 rather than passing an empty context to the LLM provider. This avoids a specific bad outcome: the model answering from its own background knowledge because the context block it received was empty, with no signal to the user that retrieval failed rather than simply finding the question unanswerable.

### 4. Context formatting: timestamps as anchors

```python
# backend/services/llm_client.py
def _format_chunks_for_qa(chunks):
    for c in chunks:
        mm, ss = int(c.start_ts // 60), int(c.start_ts % 60)
        lines.append(f"[{mm:02d}:{ss:02d}] {c.text}")
```

Each retrieved chunk is prefixed with its `[MM:SS]` start time before being handed to the LLM provider. This is what makes the citation requirement in the system prompt *enforceable* — the model has a concrete timestamp token sitting right next to each piece of content, so "cite a timestamp" means "copy the token you were already given," not "infer a time from context." This holds regardless of which provider (Gemini or Claude) is generating the answer, since both receive identical formatted context and an identical system prompt — see [`rag-architecture.md`](rag-architecture.md#provider-abstraction-gemini-by-default).

### 5. Generation under a grounding constraint

Covered in depth in [`rag-architecture.md`](rag-architecture.md#the-grounding-constraint) — the short version: the active LLM provider is instructed to answer only from the provided chunks, cite every claim, and return one fixed decline phrase when the context is insufficient, rather than reasoning beyond what was retrieved. This instruction is identical regardless of which provider is configured.

### 6. Confidence is computed, not generated

```python
scores = [getattr(c, "_score", 0.5) for c in context_chunks]
mean_score = sum(scores) / len(scores)
confidence = "high" if mean_score > 0.75 else "medium" if mean_score > 0.55 else "low"
```

The confidence label is **not** something the LLM decides — it's a deterministic function of the retrieval similarity scores, computed before the generation call even happens. This matters: an LLM self-reporting its own confidence is a known-unreliable signal (models are frequently confidently wrong); a similarity-score-derived confidence is at least measuring something concrete — how well the question matched the indexed content — even if it's an imperfect proxy for answer correctness.

## What's defined but not wired into this path

`backend/services/health.py` defines `llm_cb` and `chroma_cb` — `CircuitBreaker` instances meant to wrap the active LLM provider and ChromaDB calls respectively, so repeated failures fail fast instead of cascading. **They exist but are not currently called from `query.py` or `llm_client.py`.** The retrieval path today calls the LLM provider and ChromaDB directly, with no circuit breaker in the live request flow. This is flagged explicitly rather than left for a reviewer to discover — see the architecture notes in [`infrastructure-architecture.md`](infrastructure-architecture.md) and the issues list in the main README.
