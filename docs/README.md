# Documentation Index

| Document | Covers |
|---|---|
| [`rag-architecture.md`](rag-architecture.md) | Why RAG over long-context, the grounding constraint, retrieval-confidence scoring, explicit scope boundaries |
| [`transcription-pipeline.md`](transcription-pipeline.md) | Whisper → faster-whisper migration rationale, audio extraction, VAD filtering, model-size tradeoffs |
| [`vector-database-workflow.md`](vector-database-workflow.md) | Chunking strategy (30s/5s overlap), embedding model choice, per-job ChromaDB collections, storage durability caveats |
| [`retrieval-process.md`](retrieval-process.md) | Request-time Q&A flow, sequence diagram, confidence calculation, what's defined-but-not-wired |
| [`evaluation-framework.md`](evaluation-framework.md) | ROUGE-L (real) vs. faithfulness/relevancy (heuristic proxies, not LLM-graded) — explicit about the difference |
| [`infrastructure-architecture.md`](infrastructure-architecture.md) | Middleware stack, singletons, what's live vs. defined-but-dormant, deployment, CI/CD |
| [`diagrams/pipeline-architecture.md`](diagrams/pipeline-architecture.md) | End-to-end Mermaid diagram matching actual execution order in `worker.py` |

## Reading order

If you're reviewing this codebase end-to-end: start with [`diagrams/pipeline-architecture.md`](diagrams/pipeline-architecture.md) for the big picture, then [`rag-architecture.md`](rag-architecture.md) for the design reasoning, then the three deep-dives (transcription, vector DB, retrieval) in pipeline order, then [`evaluation-framework.md`](evaluation-framework.md) and [`infrastructure-architecture.md`](infrastructure-architecture.md) for the surrounding engineering.

## A note on how these docs are written

Every doc in this folder distinguishes between three things, explicitly:

1. **What the code does** — described accurately against the actual implementation, not an idealized version
2. **Why it does it that way** — the tradeoff or constraint that drove the decision, where there was one worth stating
3. **What it doesn't do yet** — gaps, proxies standing in for more expensive "real" implementations, and components that exist in the codebase but aren't wired into the live request path

That third category is the one most documentation skips. It's included here on purpose — the goal is for a reader (recruiter, hiring manager, or engineer) to come away with an accurate model of the system, not a flattering one.
