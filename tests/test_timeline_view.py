"""Timeline view tests: action log with sim_time.

Tests that timeline_view.py correctly renders the timeline view.
"""
from __future__ import annotations

import pytest

from ui.timeline_view import render_timeline, render_action


def test_render_timeline():
    """test_render_timeline renders timeline view."""
    actions = [
        {"action_id": "ev-001", "sim_time": "2027-01-10", "action_type": "none", "details": {}},
        {"action_id": "ev-002", "sim_time": "2027-01-15", "action_type": "award", "details": {}},
    ]
    timeline = render_timeline(actions)
    assert timeline["title"] == "Timeline View"
    assert "actions" in timeline
    assert len(timeline["actions"]) == 2


def test_render_action():
    """test_render_action renders action item."""
    action = render_action(
        "ev-001",
        "2027-01-10",
        "award",
        {"bid": "bidA", "po": "PO-1001"},
    )
    assert action["action_id"] == "ev-001"
    assert action["sim_time"] == "2027-01-10"
    assert action["action_type"] == "award"
    assert action["details"] == {"bid": "bidA", "po": "PO-1001"}


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
