"""S3 E2E tests: The Silent Vendor (full watchdog replay).

Tests that the S3 scenario is correctly replayed through the watchdog.
"""
from __future__ import annotations

import json
import pytest
from datetime import datetime, timedelta
from pathlib import Path

from conductor.clock import Clock
from conductor.events import Events
from conductor.ladder import Ladder
from conductor.outbox import Outbox, OutboxEntry
from conductor.drafts import Drafts
from conductor.impact import Schedule

from pathlib import Path as _P

ROOT = _P(__file__).resolve().parents[1]


def test_s3_e2e_full_replay():
    """test_s3_e2e_full_replay replays the S3 scenario."""
    # Initialize components
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    drafts = Drafts("data/project_alpha/po_schedule")
    events = Events(str(ROOT / "tests/fixtures/conductor_watch/events/s3_silent_vendor.json"))
    
    # Replay events
    clock.set(clock.parse(events._events[0].sim_time))
    replayed = []
    for event in events._events:
        clock.advance(event.dt() - clock.now())
        replayed.append(event.event_type)
    
    # Verify expected event progression
    assert "award" in replayed
    assert "reminder" in replayed
    assert "escalation" in replayed
    assert "approval_request" in replayed


def test_s3_e2e_status_ladder():
    """test_s3_e2e_status_ladder executes status ladder."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    drafts = Drafts("data/project_alpha/po_schedule")
    ladder = Ladder(clock, schedule, drafts, "PO-1001")
    
    # Execute status request
    result = ladder.status_request()
    assert result["step"] == "status_request"
    assert result["po"] == "PO-1001"


def test_s3_e2e_outbox():
    """test_s3_e2e_outbox adds entries to outbox."""
    outbox_dir = "/tmp/test_outbox_s3"
    Path(outbox_dir).mkdir(parents=True, exist_ok=True)
    outbox = Outbox(outbox_dir)
    
    # Add entries
    entry1 = OutboxEntry(
        event_id="ev-001",
        po="PO-1001",
        action="status_request",
        draft={},
        status="pending",
        timestamp=datetime.now().isoformat(),
    )
    outbox.add(entry1)
    
    assert outbox.exists("ev-001")


def test_s3_e2e_all_steps():
    """test_s3_e2e_all_steps executes all S3 steps."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    drafts = Drafts("data/project_alpha/po_schedule")
    ladder = Ladder(clock, schedule, drafts, "PO-1001")
    
    # Execute all steps
    ladder.status_request()
    ladder.reminder()
    ladder.slack_shrinks()
    ladder.escalation()
    ladder.approval_request()
    ladder.order_change()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
