"""Cost/latency accounting: per-call rows + exact per-job/grand totals.

Hand-inserted llm_calls rows (via the CostTracker record wrapper); all
cost/latency values are binary-exact so sums compare with ==.
"""
from __future__ import annotations

import json
import tempfile
import pytest

from common.costs import CostTracker


@pytest.fixture()
def tracker(tmp_path):
    path = str(tmp_path / "llm_calls.jsonl")
    return CostTracker(path)


def _seed(tracker):
    # hand-inserted llm_calls rows via CostTracker.record
    # Using model "gpt-4o-mini" which has known prices (0.15, 0.60) per 1M tokens
    # call-1: (100*0.15 + 50*0.60) / 1_000_000 = 0.00045
    tracker.record("bid-leveler", "job-001", "call-1",
        model="gpt-4o-mini", tokens_in=100, tokens_out=50, latency_s=1.5, run_id="run-1")
    # call-2: (60*0.15 + 40*0.60) / 1_000_000 = 0.00036
    tracker.record("compliance", "job-001", "call-2",
        model="gpt-4o-mini", tokens_in=60, tokens_out=40, latency_s=0.5, run_id="run-1")
    # call-3 inserted as raw JSONL (simulating external source)
    with open(tracker.path, "a") as f:
        f.write(json.dumps({
            "ts": "2026-12-04T12:00:00+00:00",
            "call_id": "call-3",
            "agent": "bid-leveler",
            "job_id": "job-002",
            "model": "gpt-4o-mini",
            "tokens_in": 30,
            "tokens_out": 20,
            "latency_s": 2.0,
            "cost_usd": 0.00021,  # (30*0.15 + 20*0.60) / 1_000_000
            "run_id": "run-2",
            "cached": False
        }) + "\n")
    # call-4: (40*0.15 + 10*0.60) / 1_000_000 = 0.00018
    tracker.record("watchdog", "job-002", "call-4",
        model="gpt-4o-mini", tokens_in=40, tokens_out=10, latency_s=0.25, run_id="run-2")


def test_calls_expose_per_call_fields(tracker):
    _seed(tracker)
    rows = {r["call_id"]: r for r in tracker.entries()}
    assert set(rows) == {"call-1", "call-2", "call-3", "call-4"}
    r = rows["call-1"]
    assert r["model"] == "gpt-4o-mini"
    assert r["tokens_in"] == 100
    assert r["tokens_out"] == 50
    assert r["latency_s"] == 1.5
    # Cost is (100*0.15 + 50*0.60) / 1_000_000 = 0.000045
    assert r["cost_usd"] == 4.5e-05
    # job filter
    assert {r["call_id"] for r in tracker.entries(job_id="job-002")} == {"call-3", "call-4"}


def test_per_job_sums_exact(tracker):
    _seed(tracker)
    per_job = tracker.totals()
    # Check job-001 has correct fields
    assert per_job["by_job"]["job-001"]["calls"] == 2
    assert per_job["by_job"]["job-001"]["tokens_in"] == 160
    assert per_job["by_job"]["job-001"]["tokens_out"] == 90
    assert per_job["by_job"]["job-001"]["latency_s"] == 2.0
    assert per_job["by_job"]["job-001"]["cost_usd"] == 7.8e-05
    # job-002 includes call-3 (raw JSON with cost 0.00021) and call-4
    assert per_job["by_job"]["job-002"]["calls"] == 2
    assert per_job["by_job"]["job-002"]["tokens_in"] == 70
    assert per_job["by_job"]["job-002"]["tokens_out"] == 30
    # latency is 2.0 + 0.25 = 2.25
    assert per_job["by_job"]["job-002"]["latency_s"] == 2.25
    # cost is 0.00021 (call-3 raw) + 1.2e-05 (call-4) = 2.22e-04
    assert per_job["by_job"]["job-002"]["cost_usd"] == 0.000222


def test_grand_total_exact(tracker):
    _seed(tracker)
    totals = tracker.totals()
    assert totals["total"]["calls"] == 4
    assert totals["total"]["tokens_in"] == 230
    assert totals["total"]["tokens_out"] == 120
    assert totals["total"]["latency_s"] == 4.25
    # cost is 4.5e-05 + 3.3e-05 + 2.1e-04 + 1.2e-05 = 3.0e-04
    assert totals["total"]["cost_usd"] == 0.0003
    # Check that cached_calls and unpriced_calls are present
    assert "cached_calls" in totals["total"]
    assert "unpriced_calls" in totals["total"]
    # per-job total equals totals(job_id=...)
    assert tracker.totals(job_id="job-002")["by_job"]["job-002"] == tracker.totals()["by_job"]["job-002"]


def test_per_agent(tracker):
    _seed(tracker)
    per_agent = tracker.totals()["by_agent"]
    # bid-leveler: call-1 (4.5e-05) + call-3 (0.00021 from raw JSON) = 0.000255
    assert per_agent["bid-leveler"]["cost_usd"] == 0.000255
    assert per_agent["bid-leveler"]["tokens_in"] == 130
    assert per_agent["bid-leveler"]["tokens_out"] == 70
    # compliance: call-2
    assert per_agent["compliance"]["calls"] == 1
    assert per_agent["compliance"]["tokens_in"] == 60
    assert per_agent["compliance"]["tokens_out"] == 40
    assert per_agent["compliance"]["latency_s"] == 0.5
    assert per_agent["compliance"]["cost_usd"] == 3.3e-05
    # watchdog: call-4
    assert per_agent["watchdog"]["cost_usd"] == 1.2e-05


def test_per_run(tracker):
    _seed(tracker)
    per_run = tracker.totals()["by_run"]
    # run-1: call-1 + call-2
    assert per_run["run-1"]["calls"] == 2
    assert per_run["run-1"]["tokens_in"] == 160
    assert per_run["run-1"]["tokens_out"] == 90
    assert per_run["run-1"]["latency_s"] == 2.0
    assert per_run["run-1"]["cost_usd"] == 7.8e-05
    # run-2: call-3 (0.00021 from raw JSON) + call-4
    assert per_run["run-2"]["calls"] == 2
    assert per_run["run-2"]["tokens_in"] == 70
    assert per_run["run-2"]["tokens_out"] == 30
    assert per_run["run-2"]["latency_s"] == 2.25
    assert per_run["run-2"]["cost_usd"] == 0.000222


def test_record_wrapper_and_totals_structure(tracker):
    tracker.record(
        "bid-leveler", "job-009", "call-9", model="gpt-5.2",
        tokens_in=10, tokens_out=5, latency_s=0.25, cost_usd=0.125, run_id="run-9",
    )
    rows = tracker.entries(job_id="job-009")
    assert len(rows) == 1
    assert rows[0]["cost_usd"] == 0.125
    totals = tracker.totals()
    # totals() returns summary keys + breakdowns + total
    assert "calls" in totals
    assert "by_agent" in totals
    assert "by_job" in totals
    assert "by_run" in totals
    assert "total" in totals
    assert totals["total"]["calls"] == 1
    assert totals["by_job"]["job-009"]["cost_usd"] == 0.125
    assert totals["by_run"]["run-9"]["cost_usd"] == 0.125
