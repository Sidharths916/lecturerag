# Evaluation Framework

Implementation: [`eval/run_evals.py`](../eval/run_evals.py), [`eval/metrics.py`](../eval/metrics.py), [`eval/questions.json`](../eval/questions.json), [`eval/test_set.json`](../eval/test_set.json)

## What this is, stated plainly

A CLI orchestrator that submits real lectures to a running instance of the API, polls until processing completes, asks a fixed set of hand-written questions, and scores the answers against three metrics. Results are written to `eval/results/summary.json`.

**Test corpus**: 3 public lectures (MIT 6.001 SICP, Stanford CS229 ML intro, MIT 18.065 Matrix Methods), 50 manually-written question/reference-answer pairs across them (~17 questions per lecture) — see [`eval/questions.json`](../eval/questions.json).

**As of this repository snapshot, the eval suite has not been run against a live deployment.** `eval/results/summary.json` is a placeholder with `n: 0` and `null` means — not fabricated numbers. Running it requires a working LLM provider key (Gemini's free tier is sufficient) and a running instance; see the README for the exact command.

## The three metrics, and what each one actually measures

### 1. ROUGE-L F1 — real, standard metric

```python
# eval/metrics.py
def rouge_l(hypothesis, reference):
    lcs = _lcs_length(tokenize(hypothesis), tokenize(reference))
    precision = lcs / len(hypothesis_tokens)
    recall    = lcs / len(reference_tokens)
```

A from-scratch implementation of the standard Longest-Common-Subsequence-based ROUGE-L (precision, recall, F1). This is exactly what the established `rouge-score` library computes — reimplemented here directly rather than as a dependency, but the algorithm is the well-known one, not a custom variant.

**What it measures**: lexical/n-gram overlap between the model's answer and a human-written reference answer. **What it doesn't measure**: whether the answer is *correct* — a paraphrased correct answer with little word overlap scores low; a wrong answer that happens to reuse reference vocabulary scores artificially high.

### 2. Faithfulness — heuristic proxy, not LLM-graded

```python
# eval/metrics.py
def faithfulness_score(answer, context_chunks):
    """
    Proxy faithfulness: fraction of answer sentences whose key nouns/verbs
    appear in at least one context chunk. Range [0, 1].
    This is a lightweight heuristic — real ragas uses an LLM entailment check.
    """
```

**Stated directly: this is a word-overlap heuristic, not the LLM-based entailment check that frameworks like `ragas` actually use for faithfulness.** The implementation tokenizes each sentence in the answer, checks what fraction of its content words (4+ characters) also appear in the retrieved context, and counts a sentence as "supported" if that overlap is ≥50%.

This is a legitimate **cheap proxy** — it catches the most obvious failure mode (an answer that introduces entirely unrelated vocabulary not present anywhere in the retrieved chunks) without requiring an additional LLM call per evaluation. It will **not** catch a sentence that uses only context vocabulary but draws an unsupported logical conclusion from it. A real faithfulness score (ragas-style) would ask a separate LLM call: "is this claim entailed by this context?" — that's a meaningfully stronger signal and a documented, scoped-out improvement, not an oversight.

### 3. Answer relevancy — heuristic proxy, not LLM-graded

```python
def answer_relevancy_score(answer, question):
    """
    Proxy relevancy: cosine-style overlap between question and answer token sets.
    """
```

Same category of honesty required here: this is token-overlap between the question and answer (normalized by a geometric-mean-of-set-sizes formula, loosely cosine-similarity-shaped but operating on raw token sets, not embeddings). It explicitly scores 0 when the answer matches the system's fixed "not found" decline phrase — so a correct, honest refusal isn't penalized as if it were an off-topic answer, but it's also not rewarded for being correct, just not double-penalized.

**What a real relevancy score would do differently**: embed the question, embed a *generated reverse question* from the answer (the actual ragas approach), and compare embeddings — capturing semantic relevance rather than shared vocabulary.

## Why proxies instead of real ragas integration

This is a legitimate engineering tradeoff, not a shortcut taken to avoid the work:

- Real `ragas` faithfulness/relevancy scoring requires **additional LLM calls per evaluated answer** — for 50 questions, that's 50-100+ extra API calls, with associated cost and latency, every time the eval suite runs
- The proxies are fast enough to run as a pre-commit or CI smoke check; LLM-graded metrics are not
- `eval/metrics.py` is structured so that swapping in real ragas scoring is a function-body change, not an architecture change — `run_evals.py` calls `faithfulness_score(answer, context)` and `answer_relevancy_score(answer, question)` as black-box functions; either could be replaced with a ragas call without touching the orchestrator

## How to run it

```bash
# Full suite — all 3 lectures, 50 questions (requires an LLM provider key and a running server)
python -m eval.run_evals --base-url http://localhost:8000

# Smoke test — 1 lecture only, faster iteration
python -m eval.run_evals --base-url http://localhost:8000 --max-lectures 1
```

The orchestrator runs in four phases (submit all → wait for all → ask + score → aggregate), printing per-question scores as it goes and writing the full per-question breakdown plus aggregate mean/stdev to `eval/results/summary.json`.

## What's not covered by this eval suite

- **No retrieval-quality metric** (e.g. precision@k against a labeled relevant-chunk set) — only end-to-end answer quality is measured, not whether the *right chunks* were retrieved
- **No latency/cost tracking** — the eval measures answer quality only, not pipeline performance per lecture
- **No regression gating in CI** — `eval/run_evals.py` is not currently wired into the GitHub Actions pipeline as a merge gate (it requires real API costs and a long-running video pipeline, which doesn't fit a per-PR check); it's a manual/scheduled tool, not a CI blocker
