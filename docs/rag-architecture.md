# RAG Architecture

## Why RAG, not a long-context dump

A 60-minute lecture transcript is roughly 8,000–10,000 words. That fits in a single LLM context window today — so why retrieve at all instead of just pasting the whole transcript into every question?

Three reasons, in order of importance for this project:

1. **Grounding is verifiable, not just plausible.** Retrieval narrows the model's input to 5 specific chunks with known timestamps. The citation in the answer is *traceable* back to an exact chunk ID and time range — not the model's claim about where in a 10,000-word block it found something.
2. **Cost and latency scale with chunks retrieved, not lecture length.** A 3-hour lecture and a 20-minute lecture cost the same per question, because both retrieve top-5 chunks regardless of source length.
3. **It's the pattern that generalizes.** Long-context stuffing works until it doesn't — multi-lecture courses, semester-long corpora, or anything beyond single-document Q&A needs retrieval. Building it now means the architecture doesn't need to be redone later.

## Retrieval-augmented generation, concretely

```mermaid
flowchart LR
    Q[User Question] --> EMB[Embed question<br/>all-MiniLM-L6-v2]
    EMB --> SEARCH[ChromaDB cosine search<br/>top-5 nearest chunks]
    SEARCH --> CTX[Format chunks as<br/>MM:SS timestamped context]
    CTX --> PROMPT[LLM Provider with grounding-constrained<br/>system prompt]
    PROMPT --> ANS[Answer + citations<br/>+ confidence score]

    style Q fill:#e8f0fe,stroke:#4285f4
    style SEARCH fill:#e6f4ea,stroke:#34a853
    style PROMPT fill:#fce8e6,stroke:#ea4335
```

Implementation: [`backend/router/query.py`](../backend/router/query.py) → [`backend/pipeline/indexer.py::query_chunks()`](../backend/pipeline/indexer.py) → [`backend/services/llm_client.py::ask_question()`](../backend/services/llm_client.py).

## Provider abstraction: Gemini by default

Before the grounding constraint, one structural note worth being upfront about: `backend/services/llm_client.py` does not call any single LLM vendor's SDK directly. It defines an `LLMProvider` interface with two implementations — `GeminiProvider` and `AnthropicProvider` — selected via the `LLM_PROVIDER` environment variable, defaulting to **Gemini**.

This wasn't the original design. The first version of this project called the Anthropic SDK directly, which meant the project was unusable without a paid Claude API key — including by the project's own author. Gemini offers a genuine free tier (not a trial credit that expires), so it's the default; Claude remains available as an opt-in via `LLM_PROVIDER=anthropic` for anyone who has a key and prefers it.

The abstraction is deliberately thin: both providers implement one method, `generate(system, user_message, max_tokens, temperature) -> str`. Everything that should *not* vary between providers — prompt construction, summary parsing, citation assembly, confidence scoring — lives outside the provider classes entirely, in shared functions both call into. **Swapping providers changes which model answers questions. It does not change the grounding constraints, the citation format, or the API response shape.** That separation is the point: the architecture below is a property of the system's prompting strategy, not of any specific vendor's model.

## The grounding constraint

The single most important design decision in this project is not the retrieval mechanism — it's the system prompt that constrains what the LLM is allowed to do with what it retrieves, regardless of which provider is answering:

```text
Rules:
- Answer ONLY using the provided context chunks.
- Every factual claim must cite a timestamp in [MM:SS] format.
- Be concise. 2-5 sentences is usually enough.
- If the context does not contain enough information, respond with exactly:
  "The lecture does not appear to cover this topic in the retrieved segments."
- Do not speculate, invent, or reason beyond the provided context.
```

Source: [`backend/services/llm_client.py`](../backend/services/llm_client.py), `QA_SYSTEM`.

This matters because the default failure mode of any RAG system is **silent over-generalization**: the model answers fluently using its own background knowledge when retrieval comes up short, and nothing in the output signals that it happened. The fixed decline phrase is a deliberate trade — a worse user experience (a flat refusal) in exchange for a detectable one. The frontend specifically checks for that exact string to render a distinct "not found" UI state rather than treating it like a normal answer.

## Retrieval confidence, not just an answer

Every answer carries a `high` / `medium` / `low` confidence label, computed from the **mean cosine similarity of the retrieved chunks** (`backend/services/llm_client.py::ask_question()`):

| Mean similarity | Confidence |
|---|---|
| > 0.75 | high |
| > 0.55 | medium |
| ≤ 0.55 | low |

This is intentionally a *retrieval-quality* signal, not an answer-quality signal — it tells the user "how well did the question match the lecture content," which is a proxy for trustworthiness that's cheap to compute (no extra LLM call) and available before the answer is even generated.

## What this RAG implementation does **not** do

Being precise about scope matters more than padding the feature list:

- **No re-ranking.** Top-5 by raw cosine distance is used directly; there's no cross-encoder re-ranking step.
- **No query rewriting/expansion.** The user's question is embedded as-is.
- **No hybrid search.** Retrieval is purely dense/vector — no BM25 or keyword fallback.
- **No cross-lecture retrieval.** Each job gets its own ChromaDB collection; there's no querying across multiple lectures in one question.
- **Faithfulness/relevancy in `eval/metrics.py` are heuristic proxies** (word-overlap based), not LLM-graded scores — see [`evaluation-framework.md`](evaluation-framework.md) for the honest breakdown.

These are reasonable v2 directions, not oversights — they're flagged here so the scope is explicit rather than discovered during a code review.
