"""Tests for common/store.py (SQLite state store, docs/shared_infrastructure.md §7).

Uses a temp DB (pytest tmp_path); no real API, no network.
"""
from __future__ import annotations

import json

import pytest

from common.schemas import (
    Event,
    Finding,
    OutboxMessage,
    Step,
)
from common.store import Store, StepTransitionError

# Key columns from docs/shared_infrastructure.md section 7.
EXPECTED_COLUMNS = {
    "jobs": {"job_id", "goal_text", "status", "params_json", "created_at"},
    "steps": {
        "step_id", "job_id", "name", "deps", "status",
        "input_ref", "output_ref", "idempotency_key",
    },
    "findings": {"finding_id", "job_id", "agent", "json", "status"},
    "events": {"event_id", "job_id", "sim_time", "type", "payload"},
    "approvals": {
        "approval_id", "job_id", "kind", "payload", "status",
        "decided_by", "decided_at",
    },
    "outbox": {
        "msg_id", "job_id", "to", "subject", "body", "status",
        "idempotency_key", "source_finding",
    },
    "ledger": {"idempotency_key", "action", "result_ref", "created_at"},
    "llm_calls": {"call_id", "agent", "model", "tokens", "latency", "cost", "prompt_hash"},
}


@pytest.fixture()
def store(tmp_path):
    s = Store(str(tmp_path / "state.db"))
    yield s
    s.close()


def _columns(st: Store, table: str) -> set[str]:
    rows = st._conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {r["name"] for r in rows}


# ------------------------------------------------------------------ tables


def test_fresh_db_creates_all_8_tables_with_key_columns(store):
    for table, cols in EXPECTED_COLUMNS.items():
        assert _columns(store, table) >= cols, f"{table} missing columns {cols - _columns(store, table)}"


def test_fresh_file_on_disk(tmp_path):
    p = tmp_path / "state.db"
    Store(str(p))
    assert p.exists()


def test_reopen_survives_restart(tmp_path):
    p = str(tmp_path / "state.db")
    s1 = Store(p)
    s1.save_job({"job_id": "job-001", "goal_text": "do it", "status": "planning"})
    s1.close()
    s2 = Store(p)
    assert s2.get_job("job-001")["goal_text"] == "do it"
    s2.close()


# ------------------------------------------------------------- save_step


def test_save_step_lifecycle_pending_running_done(store):
    store.save_step(Step(step_id="step-001", job_id="job-001", name="parse goal"))
    assert store.get_step("step-001")["status"] == "pending"
    store.save_step(Step(step_id="step-001", job_id="job-001", name="parse goal", status="running"))
    assert store.get_step("step-001")["status"] == "running"
    store.save_step(Step(step_id="step-001", job_id="job-001", name="parse goal", status="done"))
    assert store.get_step("step-001")["status"] == "done"


def test_save_step_running_to_failed(store):
    store.save_step(Step(step_id="step-002", job_id="job-001", name="x"))
    store.save_step(Step(step_id="step-002", job_id="job-001", name="x", status="running"))
    store.save_step(Step(step_id="step-002", job_id="job-001", name="x", status="failed"))
    assert store.get_step("step-002")["status"] == "failed"


def test_pending_to_done_raises(store):
    store.save_step(Step(step_id="step-003", job_id="job-001", name="x"))
    with pytest.raises(StepTransitionError):
        store.save_step(Step(step_id="step-003", job_id="job-001", name="x", status="done"))


def test_pending_to_failed_raises(store):
    store.save_step(Step(step_id="step-004", job_id="job-001", name="x"))
    with pytest.raises(StepTransitionError):
        store.save_step(Step(step_id="step-004", job_id="job-001", name="x", status="failed"))


def test_terminal_states_cannot_resume(store):
    store.save_step(Step(step_id="step-005", job_id="job-001", name="x"))
    store.save_step(Step(step_id="step-005", job_id="job-001", name="x", status="running"))
    store.save_step(Step(step_id="step-005", job_id="job-001", name="x", status="done"))
    with pytest.raises(StepTransitionError):
        store.save_step(Step(step_id="step-005", job_id="job-001", name="x", status="running"))


def test_new_step_must_start_pending(store):
    with pytest.raises(StepTransitionError):
        store.save_step(Step(step_id="step-006", job_id="job-001", name="x", status="done"))


def test_next_ready_step_respects_deps(store):
    store.save_step(Step(step_id="a", job_id="job-001", name="a"))
    store.save_step(Step(step_id="b", job_id="job-001", name="b", depends_on=["a"]))
    assert store.next_ready_step("job-001")["step_id"] == "a"
    store.save_step(Step(step_id="a", job_id="job-001", name="a", status="running"))
    store.save_step(Step(step_id="a", job_id="job-001", name="a", status="done"))
    assert store.next_ready_step("job-001")["step_id"] == "b"


# ----------------------------------------------------------- apply_effect


def test_apply_effect_writes_ledger_and_outbox_atomically(store):
    def effect(conn):
        conn.execute(
            'INSERT INTO outbox (msg_id, job_id, "to", subject, body, status) '
            "VALUES (?,?,?,?,?,?)",
            ("msg-1", "job-001", "pm@x", "hello", "body", "queued"),
        )

    assert store.apply_effect("key-1", "queue_email", "msg-1", effect) is True
    assert store.ledger_has("key-1")
    assert store.get_outbox("msg-1")["subject"] == "hello"


def test_apply_effect_is_idempotent(store):
    calls = {"n": 0}

    def effect(conn):
        calls["n"] += 1
        conn.execute(
            'INSERT INTO outbox (msg_id, job_id, "to", subject, body, status) '
            "VALUES (?,?,?,?,?,?)",
            ("msg-2", "job-001", "pm@x", "hello", "body", "queued"),
        )

    assert store.apply_effect("key-2", "queue_email", "msg-2", effect) is True
    assert store.apply_effect("key-2", "queue_email", "msg-2", effect) is False
    assert calls["n"] == 1  # second call is a no-op


def test_apply_effect_rolls_back_both_on_failure(store):
    class EffectError(RuntimeError):
        pass

    def effect(conn):
        conn.execute(
            'INSERT INTO outbox (msg_id, job_id, "to", subject, body, status) '
            "VALUES (?,?,?,?,?,?)",
            ("msg-3", "job-001", "pm@x", "never lands", "body", "queued"),
        )
        raise EffectError("simulated crash after effect write")

    with pytest.raises(EffectError):
        store.apply_effect("key-3", "queue_email", "msg-3", effect)

    assert store.get_outbox("msg-3") is None      # effect row rolled back
    assert not store.ledger_has("key-3")          # ledger row rolled back


# ------------------------------------------------------- findings / others


def test_save_finding_roundtrip(store):
    f = Finding(
        finding_id="cc-0012",
        type="deviation",
        summary="s",
        status="verified",
        confidence=0.9,
    )
    store.save_finding("job-001", f)
    row = store.get_finding("cc-0012")
    assert row["job_id"] == "job-001"
    assert row["agent"] == "cc"  # derived from finding_id prefix
    assert row["status"] == "verified"
    assert row["json"]["summary"] == "s"


def test_save_outbox_and_event_roundtrip(store):
    store.save_outbox(
        OutboxMessage(
            msg_id="msg-9", job_id="job-001", to="a@b", subject="s", body="b"
        )
    )
    assert store.get_outbox("msg-9")["body"] == "b"
    store.save_event(
        Event(event_id="ev-1", job_id="job-001", sim_time="2027-01-05T09:00:00", type="vendor_reply")
    )
    evs = store.get_events("job-001")
    assert evs[0]["type"] == "vendor_reply"


def test_record_llm_call_roundtrip(store):
    store.record_llm_call(
        call_id="call-1", agent="conductor", model="gpt-test",
        tokens_in=100, tokens_out=50, latency=1.5, cost=0.002, prompt_hash="abc",
    )
    row = store.get_llm_calls()[0]
    assert row["tokens"] == 150  # tokens_in + tokens_out
    assert row["prompt_hash"] == "abc"
