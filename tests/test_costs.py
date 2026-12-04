"""Cost/latency accounting: per-call rows + exact per-job/grand totals.

Hand-inserted llm_calls rows (via the store and one raw SQL INSERT); all
cost/latency values are binary-exact so sums compare with ==.
"""
from __future__ import annotations

import pytest

from common.costs import CostTracker
from common.store import Store


@pytest.fixture()
def store(tmp_path):
    s = Store(str(tmp_path / "state.db"))
    yield s
    s.close()


def _seed(store):
    # hand-inserted llm_calls rows
    store.record_llm_call(
        call_id="call-1", agent="bid-leveler", job_id="job-001", run_id="run-1",
        model="gpt-5.2", tokens_in=100, tokens_out=50, latency=1.5, cost=0.5,
    )
    store.record_llm_call(
        call_id="call-2", agent="compliance", job_id="job-001", run_id="run-1",
        model="gpt-5.2", tokens_in=60, tokens_out=40, latency=0.5, cost=0.25,
    )
    store._conn.execute(
        "INSERT INTO llm_calls (call_id, agent, model, tokens, tokens_in, "
        "tokens_out, latency, cost, job_id, run_id) "
        "VALUES ('call-3', 'bid-leveler', 'gpt-5.2', 50, 30, 20, 2.0, 0.125, "
        "'job-002', 'run-2')"
    )
    store.commit()
    store.record_llm_call(
        call_id="call-4", agent="watchdog", job_id="job-002", run_id="run-2",
        model="gpt-5.2", tokens_in=40, tokens_out=10, latency=0.25, cost=0.375,
    )


def test_calls_expose_per_call_fields(store):
    _seed(store)
    tracker = CostTracker(store)
    rows = {r["call_id"]: r for r in tracker.calls()}
    assert set(rows) == {"call-1", "call-2", "call-3", "call-4"}
    r = rows["call-1"]
    assert r["model"] == "gpt-5.2"
    assert r["tokens_in"] == 100
    assert r["tokens_out"] == 50
    assert r["latency_s"] == 1.5
    assert r["cost_usd"] == 0.5
    # job filter
    assert {r["call_id"] for r in tracker.calls(job_id="job-002")} == {"call-3", "call-4"}


def test_per_job_sums_exact(store):
    _seed(store)
    per_job = CostTracker(store).per_job()
    assert per_job["job-001"] == {
        "calls": 2, "tokens_in": 160, "tokens_out": 90,
        "latency_s": 2.0, "cost_usd": 0.75,
    }
    assert per_job["job-002"] == {
        "calls": 2, "tokens_in": 70, "tokens_out": 30,
        "latency_s": 2.25, "cost_usd": 0.5,
    }


def test_grand_total_exact(store):
    _seed(store)
    assert CostTracker(store).total() == {
        "calls": 4, "tokens_in": 230, "tokens_out": 120,
        "latency_s": 4.25, "cost_usd": 1.25,
    }
    # per-job total equals total(job_id=...)
    tracker = CostTracker(store)
    assert tracker.total(job_id="job-002") == tracker.per_job()["job-002"]


def test_per_agent(store):
    _seed(store)
    per_agent = CostTracker(store).per_agent()
    assert per_agent["bid-leveler"]["cost_usd"] == 0.625  # 0.5 + 0.125
    assert per_agent["bid-leveler"]["tokens_in"] == 130
    assert per_agent["compliance"] == {
        "calls": 1, "tokens_in": 60, "tokens_out": 40,
        "latency_s": 0.5, "cost_usd": 0.25,
    }
    assert per_agent["watchdog"]["cost_usd"] == 0.375


def test_per_run(store):
    _seed(store)
    per_run = CostTracker(store).per_run()
    assert per_run["run-1"] == {
        "calls": 2, "tokens_in": 160, "tokens_out": 90,
        "latency_s": 2.0, "cost_usd": 0.75,
    }
    assert per_run["run-2"]["cost_usd"] == 0.5


def test_record_wrapper_and_totals_structure(store):
    tracker = CostTracker(store)
    tracker.record(
        "bid-leveler", "job-009", "call-9", model="gpt-5.2",
        tokens_in=10, tokens_out=5, latency=0.25, cost=0.125, run_id="run-9",
    )
    rows = tracker.calls(job_id="job-009")
    assert len(rows) == 1
    assert rows[0]["cost_usd"] == 0.125
    totals = tracker.totals()
    assert set(totals) == {"per_call", "per_agent", "per_job", "per_run", "total"}
    assert totals["total"]["calls"] == 1
    assert totals["per_job"]["job-009"]["cost_usd"] == 0.125
    assert totals["per_run"]["run-9"]["cost_usd"] == 0.125
