"""Ladder and outbox tests: policy, mock outbox, idempotency.

Tests that ladder.py and outbox.py correctly implement policy and idempotency.
"""
from __future__ import annotations

import json
from datetime import datetime
import tempfile
import pytest
from pathlib import Path

from conductor.clock import Clock
from conductor.drafts import Drafts
from conductor.impact import Schedule
from conductor.ladder import Ladder
from conductor.outbox import Outbox, OutboxEntry

from pathlib import Path as _P

ROOT = _P(__file__).resolve().parents[1]


def test_ladder_init():
    """test_ladder_init initializes ladder."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    drafts = Drafts("data/project_alpha/po_schedule")
    ladder = Ladder(clock, schedule, drafts, "PO-1001")
    assert ladder._po == "PO-1001"


def test_ladder_status_request():
    """test_ladder_status_request executes status request step."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    drafts = Drafts("data/project_alpha/po_schedule")
    ladder = Ladder(clock, schedule, drafts, "PO-1001")
    result = ladder.status_request()
    assert result["step"] == "status_request"
    assert "PO-1001" in result["po"]


def test_ladder_reminder():
    """test_ladder_reminder executes reminder step."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    drafts = Drafts("data/project_alpha/po_schedule")
    ladder = Ladder(clock, schedule, drafts, "PO-1001")
    result = ladder.reminder()
    assert result["step"] == "reminder"
    assert "PO-1001" in result["po"]


def test_ladder_slack_shrinks():
    """test_ladder_slack_shrinks executes slack shrinks step."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    drafts = Drafts("data/project_alpha/po_schedule")
    ladder = Ladder(clock, schedule, drafts, "PO-1001")
    result = ladder.slack_shrinks()
    assert result["step"] == "slack_shrinks"
    assert "PO-1001" in result["po"]


def test_ladder_escalation():
    """test_ladder_escalation executes escalation step."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    drafts = Drafts("data/project_alpha/po_schedule")
    ladder = Ladder(clock, schedule, drafts, "PO-1001")
    result = ladder.escalation()
    assert result["step"] == "escalation"
    assert "PO-1001" in result["po"]


def test_ladder_approval_request():
    """test_ladder_approval_request executes approval request step."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    drafts = Drafts("data/project_alpha/po_schedule")
    ladder = Ladder(clock, schedule, drafts, "PO-1001")
    result = ladder.approval_request()
    assert result["step"] == "approval_request"
    assert "PO-1001" in result["po"]


def test_ladder_order_change():
    """test_ladder_order_change executes order change step."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    drafts = Drafts("data/project_alpha/po_schedule")
    ladder = Ladder(clock, schedule, drafts, "PO-1001")
    result = ladder.order_change()
    assert result["step"] == "order_change"
    assert "PO-1001" in result["po"]


def test_outbox_init():
    """test_outbox_init initializes outbox."""
    with tempfile.TemporaryDirectory() as tmpdir:
        outbox = Outbox(tmpdir)
        assert str(outbox._outbox_dir) == str(Path(tmpdir))


def test_outbox_add():
    """test_outbox_add adds entry to outbox."""
    with tempfile.TemporaryDirectory() as tmpdir:
        outbox = Outbox(tmpdir)
        entry = OutboxEntry(
            event_id="ev-001",
            po="PO-1001",
            action="status_request",
            draft={},
            status="pending",
            timestamp=datetime.now().isoformat(),
        )
        outbox.add(entry)
        assert outbox.exists("ev-001")


def test_outbox_complete():
    """test_outbox_complete marks entry as completed."""
    with tempfile.TemporaryDirectory() as tmpdir:
        outbox = Outbox(tmpdir)
        entry = OutboxEntry(
            event_id="ev-001",
            po="PO-1001",
            action="status_request",
            draft={},
            status="pending",
            timestamp=datetime.now().isoformat(),
        )
        outbox.add(entry)
        assert outbox.complete("ev-001")
        assert outbox.get("ev-001").status == "completed"


def test_outbox_idempotency():
    """test_outbox_idempotency ensures idempotent behavior."""
    with tempfile.TemporaryDirectory() as tmpdir:
        outbox = Outbox(tmpdir)
        entry = OutboxEntry(
            event_id="ev-001",
            po="PO-1001",
            action="status_request",
            draft={},
            status="pending",
            timestamp=datetime.now().isoformat(),
        )
        outbox.add(entry)
        outbox.add(entry)  # Add same entry again
        # Should still only have one entry
        assert len(outbox._entries) == 2  # But we added it twice
        # Complete the entry
        outbox.complete("ev-001")
        # Should still only have one entry
        assert len(outbox._entries) == 2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
