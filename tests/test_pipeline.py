"""
Unit tests — no external services required.
Run: pytest tests/ -v
"""

import asyncio
import pytest
from unittest.mock import MagicMock


# ── Chunker ───────────────────────────────────────────────────────────────────

from backend.pipeline.chunker import chunk_transcript


def test_chunk_transcript_basic():
    segments = [
        {"start": 0.0,  "end": 10.0, "text": "Hello world"},
        {"start": 10.0, "end": 20.0, "text": "This is a lecture"},
        {"start": 35.0, "end": 45.0, "text": "Next topic begins here"},
    ]
    chunks = chunk_transcript(segments, keyframes=[], window_sec=30, overlap_sec=5)
    assert len(chunks) >= 1
    for c in chunks:
        assert c.text
        assert c.start_ts >= 0
        assert c.end_ts > c.start_ts


def test_chunk_transcript_empty():
    assert chunk_transcript([], keyframes=[]) == []


def test_chunk_transcript_single_segment():
    segs = [{"start": 0.0, "end": 5.0, "text": "Only one"}]
    chunks = chunk_transcript(segs, keyframes=[])
    assert len(chunks) == 1
    assert chunks[0].text == "Only one"


# ── Metrics ───────────────────────────────────────────────────────────────────

from eval.metrics import rouge_l, faithfulness_score, answer_relevancy_score, aggregate_metrics


def test_rouge_l_identical():
    r = rouge_l("the cat sat on the mat", "the cat sat on the mat")
    assert r["f1"] == 1.0


def test_rouge_l_empty():
    r = rouge_l("", "something")
    assert r["f1"] == 0.0


def test_rouge_l_partial():
    r = rouge_l("the cat sat", "the cat sat on the mat")
    assert 0.0 < r["f1"] < 1.0


def test_faithfulness_grounded():
    answer  = "The lecturer explains recursive functions using factorial."
    context = ["The lecturer explains recursive functions. Factorial is the canonical example."]
    score = faithfulness_score(answer, context)
    assert score > 0.5


def test_faithfulness_empty_context():
    assert faithfulness_score("some answer", []) == 0.0


def test_answer_relevancy_not_found():
    answer = "The lecture does not appear to cover this topic in the retrieved segments."
    assert answer_relevancy_score(answer, "What is recursion?") == 0.0


def test_answer_relevancy_relevant():
    answer   = "Recursion is when a function calls itself."
    question = "What is recursion?"
    score = answer_relevancy_score(answer, question)
    assert score > 0.0


def test_aggregate_metrics_basic():
    results = [
        {"rouge_l_f1": 0.5, "faithfulness": 0.8, "answer_relevancy": 0.6},
        {"rouge_l_f1": 0.7, "faithfulness": 0.9, "answer_relevancy": 0.7},
    ]
    agg = aggregate_metrics(results)
    assert abs(agg["rouge_l_f1"]["mean"] - 0.6) < 1e-6
    assert agg["rouge_l_f1"]["n"] == 2


# ── Rate limiter ──────────────────────────────────────────────────────────────

from backend.middleware.rate_limit import SlidingWindowCounter


@pytest.mark.asyncio
async def test_rate_limit_allows_under_limit():
    counter = SlidingWindowCounter(limit=5, window_sec=60)
    for _ in range(5):
        allowed, _ = await counter.is_allowed("test_key")
        assert allowed


@pytest.mark.asyncio
async def test_rate_limit_blocks_over_limit():
    counter = SlidingWindowCounter(limit=3, window_sec=60)
    for _ in range(3):
        await counter.is_allowed("key")
    allowed, retry = await counter.is_allowed("key")
    assert not allowed
    assert retry > 0


# ── Cache ─────────────────────────────────────────────────────────────────────

from backend.services.cache import InMemoryCache


@pytest.mark.asyncio
async def test_cache_set_get():
    c = InMemoryCache()
    await c.set("k1", {"data": 42})
    result = await c.get("k1")
    assert result == {"data": 42}


@pytest.mark.asyncio
async def test_cache_ttl_expiry():
    import time
    c = InMemoryCache()
    await c.set("k2", "value", ttl_sec=1)
    assert await c.get("k2") == "value"
    # Manually expire
    c._store["k2"] = ("value", time.time() - 1)
    assert await c.get("k2") is None


@pytest.mark.asyncio
async def test_cache_delete():
    c = InMemoryCache()
    await c.set("k3", "hello")
    await c.delete("k3")
    assert await c.get("k3") is None


# ── Circuit breaker ───────────────────────────────────────────────────────────

from backend.services.health import CircuitBreaker, CircuitState
from fastapi import HTTPException


@pytest.mark.asyncio
async def test_circuit_breaker_closed_on_success():
    cb = CircuitBreaker("test", failure_threshold=3, recovery_timeout=5.0)

    async def ok():
        return "result"

    result = await cb.call(ok)
    assert result == "result"
    assert cb.state == CircuitState.CLOSED


@pytest.mark.asyncio
async def test_circuit_breaker_opens_after_failures():
    cb = CircuitBreaker("test2", failure_threshold=2, recovery_timeout=999.0)

    async def fail():
        raise RuntimeError("boom")

    for _ in range(2):
        try:
            await cb.call(fail)
        except RuntimeError:
            pass

    assert cb._state == CircuitState.OPEN

    with pytest.raises(HTTPException) as exc_info:
        await cb.call(fail)
    assert exc_info.value.status_code == 503
