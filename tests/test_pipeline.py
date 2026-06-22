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


# ── Auth & ownership (security fix regression tests) ──────────────────────────
#
# These exist specifically to prevent the original vulnerabilities found in
# the security audit from regressing silently: (1) the JWT path used to
# accept any "dev."-prefixed bearer token with zero signature verification,
# and (2) no route checked that the caller actually owned the job_id they
# were requesting, so any valid UUID granted full read access to anyone.

from backend.services.auth import Identity, assert_owns_job, _identity_from_jwt, _identity_from_api_key
from backend.services.job_store import JobStore


def test_jwt_mode_rejects_dev_prefixed_token():
    """
    Regression test for the original fake-JWT vulnerability: a token of the
    exact form that used to be silently accepted (`dev.<anything>`) must now
    be rejected with 501, not granted an Identity.
    """
    class FakeCreds:
        credentials = "dev.admin"

    with pytest.raises(HTTPException) as exc_info:
        _identity_from_jwt(FakeCreds())
    assert exc_info.value.status_code == 501


def test_jwt_mode_rejects_missing_credentials():
    with pytest.raises(HTTPException) as exc_info:
        _identity_from_jwt(None)
    assert exc_info.value.status_code == 501


def test_api_key_constant_time_comparison_still_validates_correctly():
    """
    Confirms the switch from `in` to hmac.compare_digest() didn't break
    correct-key acceptance or wrong-key rejection — only changes the timing
    characteristics, not the pass/fail outcome.
    """
    import hashlib
    import backend.services.auth as auth_mod

    real_key = "test-key-12345"
    real_hash = hashlib.sha256(real_key.encode()).hexdigest()
    original_hashes = auth_mod.VALID_HASHES
    auth_mod.VALID_HASHES = {real_hash}
    try:
        identity = _identity_from_api_key(real_key)
        assert identity.id.startswith("key:")

        with pytest.raises(HTTPException) as exc_info:
            _identity_from_api_key("wrong-key")
        assert exc_info.value.status_code == 403
    finally:
        auth_mod.VALID_HASHES = original_hashes


def test_assert_owns_job_allows_owner():
    owner = Identity(id="user:alice")
    assert_owns_job(owner, "user:alice")  # should not raise


def test_assert_owns_job_blocks_non_owner():
    """
    Regression test for the core IDOR vulnerability: a different identity
    must not be able to access a job it doesn't own.
    """
    attacker = Identity(id="user:mallory")
    with pytest.raises(HTTPException) as exc_info:
        assert_owns_job(attacker, "user:alice")
    # 404, not 403 -- deliberately doesn't confirm the job exists to a
    # caller who doesn't own it (avoids an existence-probing oracle)
    assert exc_info.value.status_code == 404


def test_assert_owns_job_admin_bypasses_check():
    admin = Identity(id="admin:root", role="admin")
    assert_owns_job(admin, "user:alice")  # should not raise


def test_assert_owns_job_blocks_when_owner_id_missing():
    owner = Identity(id="user:alice")
    with pytest.raises(HTTPException) as exc_info:
        assert_owns_job(owner, None)
    assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_job_store_tracks_owner_id():
    store = JobStore()
    state = await store.create("job-1", owner_id="user:alice")
    assert state.owner_id == "user:alice"

    fetched = await store.get("job-1")
    assert fetched.owner_id == "user:alice"


@pytest.mark.asyncio
async def test_job_store_distinct_owners_for_distinct_jobs():
    store = JobStore()
    await store.create("job-1", owner_id="user:alice")
    await store.create("job-2", owner_id="user:bob")

    job1 = await store.get("job-1")
    job2 = await store.get("job-2")
    assert job1.owner_id != job2.owner_id
