"""Action log: JSONL + readable timeline (docs/shared_infrastructure.md §9).

Uses temp files (pytest tmp_path); no network.
"""
from __future__ import annotations

import json

import pytest

from common.logging_utils import ActionLog


@pytest.fixture()
def log(tmp_path):
    return ActionLog(str(tmp_path / "actions.jsonl"))


# ------------------------------------------------------------- log (JSONL)


def test_log_appends_one_json_line_per_action(log):
    log.log("step", "job-001", {"name": "parse goal"})
    log.log("state_save", "job-001", {"what": "steps"})
    lines = [l for l in open(log.path, encoding="utf-8") if l.strip()]
    assert len(lines) == 2
    for line in lines:
        entry = json.loads(line)  # every JSONL line parses as JSON
        assert set(["ts", "kind", "job_id", "detail"]) <= set(entry)


def test_log_fields_and_ts_format(log):
    log.log("step", "job-001", {"name": "x"})
    entry = json.loads(open(log.path, encoding="utf-8").readline())
    assert entry["kind"] == "step"
    assert entry["job_id"] == "job-001"
    assert entry["detail"] == {"name": "x"}
    # ts is UTC ISO-8601
    from datetime import datetime

    parsed = datetime.fromisoformat(entry["ts"])
    assert parsed.tzinfo is not None
    assert entry["ts"].endswith("+00:00")


def test_sim_time_preserved_when_given(log):
    log.log("event", "job-001", {"type": "vendor_reply"}, sim_time="2027-01-05T09:00:00")
    entry = json.loads(open(log.path, encoding="utf-8").readline())
    assert entry["sim_time"] == "2027-01-05T09:00:00"


def test_sim_time_absent_when_not_given(log):
    log.log("step", "job-001", {"name": "x"})
    entry = json.loads(open(log.path, encoding="utf-8").readline())
    assert "sim_time" not in entry


# ------------------------------------------------------------- timeline


def test_timeline_is_chronologically_ordered(log):
    kinds = ["step", "specialist_call", "approval", "email", "state_save"]
    for k in kinds:
        log.log(k, "job-001", {"i": kinds.index(k)})
    tl = log.timeline("job-001")
    # rendered lines must appear in the same (chronological) order
    positions = [tl.find(f"] {k}") for k in kinds]
    assert all(p >= 0 for p in positions)
    assert positions == sorted(positions)


def test_timeline_includes_sim_time_entry(log):
    log.log("step", "job-001", {"name": "before"})
    log.log("event", "job-001", {"type": "milestone_missed"}, sim_time="2027-02-01T12:00:00")
    log.log("step", "job-001", {"name": "after"})
    tl = log.timeline("job-001")
    assert "2027-02-01T12:00:00" in tl  # sim_time entry appears in the timeline
    assert "milestone_missed" in tl


def test_timeline_filters_by_job(log):
    log.log("step", "job-001", {"name": "only-a"})
    log.log("step", "job-002", {"name": "only-b"})
    tl = log.timeline("job-001")
    assert "only-a" in tl
    assert "only-b" not in tl
    assert "job-002" not in tl


def test_timeline_is_human_readable(log):
    log.log("step", "job-001", {"name": "parse goal", "agent": "conductor"})
    tl = log.timeline("job-001")
    assert tl.startswith("Timeline for job-001 (1 entry):")
    assert "parse goal" in tl
    assert "conductor" in tl
    lines = tl.splitlines()
    assert len(lines) == 2
    assert lines[1].startswith("  [")  # indented, timestamped entry line
