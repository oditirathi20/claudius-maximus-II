"""Idempotency: same key twice -> one effect (docs/shared_infrastructure.md §8).

Uses a temp DB (pytest tmp_path); no network.
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from common.idempotency import Ledger, make_key
from common.store import Store

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def store(tmp_path):
    s = Store(str(tmp_path / "state.db"))
    yield s
    s.close()


# ------------------------------------------------------------- make_key


def test_make_key_is_sha256_hex():
    k = make_key("job-001", "queue_email", "pm@x", "notify PM", "w1")
    assert len(k) == 64
    int(k, 16)  # valid hex


def test_make_key_deterministic_and_matches_spec_construction():
    a = make_key("job-001", "queue_email", "pm@x", "notify PM")
    b = make_key("job-001", "queue_email", "pm@x", "notify PM")
    assert a == b
    # §8: key = sha256(job_id | action_type | target | purpose | window)
    expected = hashlib.sha256(
        "job-001|queue_email|pm@x|notify PM|".encode("utf-8")
    ).hexdigest()
    assert a == expected


@pytest.mark.parametrize(
    "field", ["job_id", "action_type", "target", "purpose", "window"]
)
def test_make_key_changes_with_each_input(field):
    base = dict(
        job_id="job-001", action_type="queue_email", target="pm@x",
        purpose="notify PM", window="2027-01-05",
    )
    assert make_key(**base) != make_key(**{**base, field: base[field] + "!"})


def test_different_windows_different_keys():
    k1 = make_key("job-001", "queue_email", "pm@x", "notify PM", "2027-01-05")
    k2 = make_key("job-001", "queue_email", "pm@x", "notify PM", "2027-01-06")
    assert k1 != k2


def test_make_key_identical_across_processes():
    here = make_key("job-001", "queue_email", "pm@x", "notify PM", "w1")
    code = (
        "from common.idempotency import make_key; "
        "print(make_key('job-001', 'queue_email', 'pm@x', 'notify PM', 'w1'))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, cwd=REPO_ROOT, check=True,
    )
    assert out.stdout.strip() == here


# ---------------------------------------------------------------- Ledger


def test_try_acquire_true_exactly_once_then_false(store):
    ledger = Ledger(store)
    key = make_key("job-001", "queue_email", "pm@x", "notify PM")
    assert ledger.try_acquire(key, "queue_email", "msg-1") is True
    assert ledger.try_acquire(key, "queue_email", "msg-1") is False
    assert ledger.try_acquire(key, "queue_email", "msg-1") is False


def test_has_agrees_with_ledger_table(store):
    ledger = Ledger(store)
    key = make_key("job-001", "queue_email", "pm@x", "notify PM")
    assert ledger.has(key) is False
    assert ledger.try_acquire(key, "queue_email", "msg-1") is True
    assert ledger.has(key) is True
    # direct table check
    row = store._conn.execute(
        "SELECT action, result_ref FROM ledger WHERE idempotency_key=?", (key,)
    ).fetchone()
    assert row is not None
    assert row["action"] == "queue_email"
    assert row["result_ref"] == "msg-1"
    # unrelated key absent
    other = make_key("job-002", "queue_email", "pm@x", "notify PM")
    assert ledger.has(other) is False


def test_same_key_twice_one_effect(store):
    ledger = Ledger(store)
    key = make_key("job-001", "queue_email", "pm@x", "notify PM")
    calls = {"n": 0}

    def effect(conn):
        calls["n"] += 1
        conn.execute(
            'INSERT INTO outbox (msg_id, job_id, "to", subject, body, status) '
            "VALUES (?,?,?,?,?,?)",
            ("msg-1", "job-001", "pm@x", "hello", "body", "queued"),
        )

    assert ledger.try_acquire(key, "queue_email", "msg-1", effect) is True
    assert ledger.try_acquire(key, "queue_email", "msg-1", effect) is False
    assert calls["n"] == 1  # the effect ran exactly once
    assert store.get_outbox("msg-1")["subject"] == "hello"


def test_different_keys_independent(store):
    ledger = Ledger(store)
    k1 = make_key("job-001", "queue_email", "pm@x", "notify PM", "w1")
    k2 = make_key("job-001", "queue_email", "pm@x", "notify PM", "w2")
    assert ledger.try_acquire(k1) is True
    assert ledger.try_acquire(k2) is True  # different window -> fresh key
