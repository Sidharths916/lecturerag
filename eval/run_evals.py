#!/usr/bin/env python3
"""
eval/run_evals.py — End-to-end evaluation orchestrator.

Submits each test lecture, waits for processing, then runs all Q&A pairs
and scores results.  Writes eval/results/summary.json on completion.

Usage:
  python -m eval.run_evals --base-url http://localhost:8000 [--max-lectures N]
"""

import argparse
import json
import time
import sys
from pathlib import Path

import requests

from eval.metrics import rouge_l, faithfulness_score, answer_relevancy_score, aggregate_metrics

BASE_DIR   = Path(__file__).parent
RESULTS_DIR = BASE_DIR / "results"
RESULTS_DIR.mkdir(exist_ok=True)


# ── HTTP helpers ──────────────────────────────────────────────────────────────

def submit_url(base: str, url: str, model: str = "base") -> str:
    r = requests.post(f"{base}/api/process", data={"url": url, "whisper_model": model}, timeout=30)
    r.raise_for_status()
    return r.json()["job_id"]


def wait_for_ready(base: str, job_id: str, timeout_sec: int = 1800, poll_interval: int = 5) -> dict:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        r = requests.get(f"{base}/api/status/{job_id}", timeout=10)
        r.raise_for_status()
        status = r.json()
        print(f"  [{job_id[:8]}] {status['stage']:>12}  {status['progress']*100:5.1f}%  {status['message']}", flush=True)
        if status["stage"] == "ready":
            return status
        if status["stage"] == "error":
            raise RuntimeError(f"Job {job_id} failed: {status['message']}")
        time.sleep(poll_interval)
    raise TimeoutError(f"Job {job_id} did not complete within {timeout_sec}s")


def ask(base: str, job_id: str, question: str) -> dict:
    r = requests.post(
        f"{base}/api/ask/{job_id}",
        json={"question": question},
        timeout=60,
    )
    r.raise_for_status()
    return r.json()


def get_summary(base: str, job_id: str) -> dict:
    r = requests.get(f"{base}/api/summary/{job_id}", timeout=30)
    r.raise_for_status()
    return r.json()


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="LectureRAG eval runner")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--max-lectures", type=int, default=None,
                        help="Limit number of test lectures (useful for quick smoke test)")
    parser.add_argument("--whisper-model", default="base")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")

    # Load test data
    test_set   = json.loads((BASE_DIR / "test_set.json").read_text())
    questions  = json.loads((BASE_DIR / "questions.json").read_text())

    if args.max_lectures:
        test_set = test_set[:args.max_lectures]

    all_results = []
    lecture_job_map = {}

    print(f"\n{'='*60}")
    print(f"LectureRAG Eval  |  {len(test_set)} lectures")
    print(f"{'='*60}\n")

    # Phase 1 — submit all lectures
    for lec in test_set:
        print(f"Submitting: {lec['title'][:60]}")
        try:
            job_id = submit_url(base, lec["url"], args.whisper_model)
            lecture_job_map[lec["id"]] = job_id
            print(f"  → job_id: {job_id}\n")
        except Exception as e:
            print(f"  ✗ Submit failed: {e}\n")

    # Phase 2 — wait for all jobs
    for lec in test_set:
        lec_id = lec["id"]
        job_id = lecture_job_map.get(lec_id)
        if not job_id:
            continue
        print(f"\nWaiting for: {lec['title'][:60]}")
        try:
            wait_for_ready(base, job_id)
            print(f"  ✓ Ready\n")
        except Exception as e:
            print(f"  ✗ {e}\n")
            lecture_job_map[lec_id] = None

    # Phase 3 — run Q&A and score
    for lec in test_set:
        lec_id = lec["id"]
        job_id = lecture_job_map.get(lec_id)
        if not job_id:
            print(f"Skipping {lec_id} (no job)\n")
            continue

        lec_qs = [q for q in questions if q["lecture_id"] == lec_id]
        print(f"Evaluating {len(lec_qs)} questions for: {lec['title'][:55]}")

        # Fetch summary for context quality check
        try:
            summary = get_summary(base, job_id)
            summary_sections = [s["content"] for s in summary.get("sections", [])]
        except Exception:
            summary_sections = []

        for i, qa in enumerate(lec_qs):
            try:
                resp = ask(base, job_id, qa["question"])
                answer  = resp["answer"]
                context = [c["text"] for c in resp.get("citations", [])]

                rl   = rouge_l(answer, qa["reference_answer"])
                faith = faithfulness_score(answer, context)
                relv  = answer_relevancy_score(answer, qa["question"])

                result = {
                    "lecture_id":        lec_id,
                    "question":          qa["question"],
                    "reference_answer":  qa["reference_answer"],
                    "model_answer":      answer,
                    "confidence":        resp.get("confidence"),
                    "rouge_l_precision": rl["precision"],
                    "rouge_l_recall":    rl["recall"],
                    "rouge_l_f1":        rl["f1"],
                    "faithfulness":      faith,
                    "answer_relevancy":  relv,
                    "n_citations":       len(resp.get("citations", [])),
                }
                all_results.append(result)
                print(f"  [{i+1:2d}/{len(lec_qs)}] ROUGE-L={rl['f1']:.3f}  faith={faith:.3f}  relv={relv:.3f}")
            except Exception as e:
                print(f"  [{i+1:2d}/{len(lec_qs)}] ✗ Error: {e}")

    # Phase 4 — aggregate and write
    agg = aggregate_metrics(all_results)

    summary_output = {
        "eval_timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "base_url":       base,
        "n_lectures":     len(test_set),
        "n_questions":    len(all_results),
        "aggregate":      agg,
        "per_question":   all_results,
    }

    out_path = RESULTS_DIR / "summary.json"
    out_path.write_text(json.dumps(summary_output, indent=2))

    print(f"\n{'='*60}")
    print("RESULTS")
    print(f"{'='*60}")
    for k, v in agg.items():
        print(f"  {k:25s}  mean={v['mean']:.4f}  stdev={v['stdev']:.4f}  n={v['n']}")
    print(f"\nFull results saved to: {out_path}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
