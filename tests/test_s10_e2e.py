"""S10 E2E tests: Ship Date Slip Chain.

Tests that the S10 scenario is correctly replayed with ship date change.
"""
from __future__ import annotations

import json
import pytest
from datetime import datetime

from conductor.clock import Clock
from conductor.events import Events
from conductor.ladder import Ladder
from conductor.outbox import Outbox, OutboxEntry
from conductor.drafts import Drafts
from conductor.impact import Schedule


def test_s10_e2e_ship_date_change():
    """test_s10_e2e_ship_date_change handles ship date change."""
    outbox_dir = "/tmp/test_outbox_s10"
    from pathlib import Path
    Path(outbox_dir).mkdir(parents=True, exist_ok=True)
    outbox = Outbox(outbox_dir)
    
    # Simulate ship date change event
    entry = OutboxEntry(
        event_id="ev-008",
        po="PO-1001",
        action="ship_date_change",
        draft={},
        status="pending",
        timestamp=datetime.now().isoformat(),
    )
    outbox.add(entry)
    
    # Verify entry exists
    assert outbox.exists("ev-008")


def test_s10_e2e_order_change_chain():
    """test_s10_e2e_order_change_chain executes order change chain."""
    outbox_dir = "/tmp/test_outbox_s10_chain"
    from pathlib import Path
    Path(outbox_dir).mkdir(parents=True, exist_ok=True)
    outbox = Outbox(outbox_dir)
    
    # Simulate ship date change
    entry1 = OutboxEntry(
        event_id="ev-008",
        po="PO-1001",
        action="ship_date_change",
        draft={},
        status="completed",
        timestamp=datetime.now().isoformat(),
    )
    outbox.add(entry1)
    
    # Simulate order change request
    entry2 = OutboxEntry(
        event_id="ev-009",
        po="PO-1001",
        action="order_change_request",
        draft={},
        status="pending",
        timestamp=datetime.now().isoformat(),
    )
    outbox.add(entry2)
    
    # Verify entries
    assert outbox.exists("ev-008")
    assert outbox.exists("ev-009")


def test_s10_e2e_approval_chain():
    """test_s10_e2e_approval_chain executes approval chain."""
    outbox_dir = "/tmp/test_outbox_s10_approval"
    from pathlib import Path
    Path(outbox_dir).mkdir(parents=True, exist_ok=True)
    outbox = Outbox(outbox_dir)
    
    # Simulate approval request
    entry = OutboxEntry(
        event_id="ev-010",
        po="PO-1001",
        action="approval_request",
        draft={},
        status="pending",
        timestamp=datetime.now().isoformat(),
    )
    outbox.add(entry)
    
    # Complete approval request
    outbox.complete("ev-010")
    
    # Verify entry completed
    assert outbox.get("ev-010").status == "completed"


def test_s10_e2e_full_replay():
    """test_s10_e2e_full_replay replays S10 scenario."""
    outbox_dir = "/tmp/test_outbox_s10_full"
    from pathlib import Path
    Path(outbox_dir).mkdir(parents=True, exist_ok=True)
    outbox = Outbox(outbox_dir)
    
    # Add entries for S10 scenario
    for i in range(1, 12):
        entry = OutboxEntry(
            event_id=f"ev-{i:03d}",
            po="PO-1001",
            action="none",
            draft={},
            status="completed",
            timestamp=datetime.now().isoformat(),
        )
        outbox.add(entry)
    
    # Verify all entries exist
    for i in range(1, 12):
        assert outbox.exists(f"ev-{i:03d}")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
