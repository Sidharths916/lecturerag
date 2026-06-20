"""
eval/metrics.py — ROUGE-L and lightweight faithfulness scoring.

Usage:
  from eval.metrics import rouge_l, faithfulness_score, answer_relevancy_score
"""

import re
from typing import Optional


# ── ROUGE-L ───────────────────────────────────────────────────────────────────

def _tokenize(text: str) -> list[str]:
    return re.findall(r'\b\w+\b', text.lower())


def _lcs_length(a: list, b: list) -> int:
    """Classic DP LCS — O(nm)."""
    n, m = len(a), len(b)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            if a[i-1] == b[j-1]:
                dp[i][j] = dp[i-1][j-1] + 1
            else:
                dp[i][j] = max(dp[i-1][j], dp[i][j-1])
    return dp[n][m]


def rouge_l(hypothesis: str, reference: str) -> dict[str, float]:
    """
    Compute ROUGE-L precision, recall, F1.
    Returns {"precision": p, "recall": r, "f1": f}.
    """
    h_toks = _tokenize(hypothesis)
    r_toks = _tokenize(reference)

    if not h_toks or not r_toks:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0}

    lcs = _lcs_length(h_toks, r_toks)
    precision = lcs / len(h_toks)
    recall    = lcs / len(r_toks)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    return {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}


# ── Faithfulness (no-LLM proxy) ───────────────────────────────────────────────

def faithfulness_score(answer: str, context_chunks: list[str]) -> float:
    """
    Proxy faithfulness: fraction of answer sentences whose key nouns/verbs
    appear in at least one context chunk.  Range [0, 1].
    This is a lightweight heuristic — real ragas uses an LLM entailment check.
    """
    if not context_chunks or not answer.strip():
        return 0.0

    context_text = " ".join(context_chunks).lower()
    context_words = set(re.findall(r'\b\w{4,}\b', context_text))  # 4+ char words

    sentences = [s.strip() for s in re.split(r'[.!?]+', answer) if s.strip()]
    if not sentences:
        return 0.0

    supported = 0
    for sent in sentences:
        sent_words = set(re.findall(r'\b\w{4,}\b', sent.lower()))
        if not sent_words:
            supported += 1  # empty / short sentence — don't penalise
            continue
        overlap = len(sent_words & context_words) / len(sent_words)
        if overlap >= 0.5:  # at least half of content words are grounded
            supported += 1

    return round(supported / len(sentences), 4)


# ── Answer relevancy (no-LLM proxy) ──────────────────────────────────────────

def answer_relevancy_score(answer: str, question: str) -> float:
    """
    Proxy relevancy: cosine-style overlap between question and answer token sets.
    Range [0, 1].  Penalises "not found" responses.
    """
    NOT_FOUND = "the lecture does not appear"
    if NOT_FOUND in answer.lower():
        return 0.0

    q_words = set(re.findall(r'\b\w{3,}\b', question.lower()))
    a_words = set(re.findall(r'\b\w{3,}\b', answer.lower()))

    if not q_words or not a_words:
        return 0.0

    intersection = q_words & a_words
    score = len(intersection) / (len(q_words) ** 0.5 * len(a_words) ** 0.5)
    return round(min(score, 1.0), 4)


# ── Aggregate helper ─────────────────────────────────────────────────────────

def aggregate_metrics(results: list[dict]) -> dict:
    """
    Given a list of per-question result dicts (output of run_evals.py),
    compute mean ± std for each metric.
    """
    import statistics

    keys = ["rouge_l_f1", "faithfulness", "answer_relevancy"]
    out = {}
    for k in keys:
        vals = [r[k] for r in results if k in r and r[k] is not None]
        if vals:
            out[k] = {
                "mean":   round(statistics.mean(vals), 4),
                "stdev":  round(statistics.stdev(vals), 4) if len(vals) > 1 else 0.0,
                "n":      len(vals),
            }
    return out
