"""Data tests: POs, schedule, watchdog events, S3/S10 answer keys.

Tests that the watchdog data is correctly structured.
"""
from __future__ import annotations

import json

from pathlib import Path

from pathlib import Path as _P

ROOT = _P(__file__).resolve().parents[1]


def test_pos_csv():
    """test_pos_csv loads the PO data."""
    with (ROOT / "tests/fixtures/conductor_watch/po_schedule/pos.csv").open() as f:
        lines = f.readlines()
    assert len(lines) == 4  # header + 3 bids
    assert "po_id,item,vendor,qty,price,promised_ship_date,need_by,status" in lines[0]


def test_schedule_csv():
    """test_schedule_csv loads the schedule data."""
    with (ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv").open() as f:
        lines = f.readlines()
    assert len(lines) == 8  # header + 7 milestones
    assert "milestone,start,end,depends_on" in lines[0]


def test_s3_silent_vendor_events():
    """test_s3_silent_vendor_events loads the S3 event data."""
    with (ROOT / "tests/fixtures/conductor_watch/events/s3_silent_vendor.json").open() as f:
        data = json.load(f)
    assert "scenario" in data
    assert "events" in data
    assert len(data["events"]) == 10
    assert data["events"][0]["event_id"] == "ev-001"
    assert data["events"][9]["event_id"] == "ev-010"


def test_s10_crash_resume_events():
    """test_s10_crash_resume_events loads the S10 event data."""
    with (ROOT / "tests/fixtures/conductor_watch/events/s10_crash_resume.json").open() as f:
        data = json.load(f)
    assert "scenario" in data
    assert "events" in data
    assert len(data["events"]) == 11
    assert data["events"][0]["event_id"] == "ev-001"
    assert data["events"][10]["event_id"] == "ev-011"


def test_s3_silent_vendor_key():
    """test_s3_silent_vendor_key loads the S3 answer key."""
    with (ROOT / "data/project_alpha/answer_key/s3_silent_vendor_key.json").open() as f:
        data = json.load(f)
    assert "expected_status_progression" in data
    assert "expected_messages" in data
    assert "expected_slack_timeline" in data
    assert len(data["expected_status_progression"]) == 6


def test_s10_crash_resume_key():
    """test_s10_crash_resume_key loads the S10 answer key."""
    with (ROOT / "data/project_alpha/answer_key/s10_crash_resume_key.json").open() as f:
        data = json.load(f)
    assert "expected_outbox_count" in data
    assert "expected_duplicate_count" in data
    assert "expected_recovery_status" in data
    assert "expected_unchanged_events" in data


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
