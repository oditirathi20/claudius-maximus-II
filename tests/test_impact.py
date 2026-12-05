"""Impact tests: schedule slack + downstream propagation.

Tests that impact.py correctly calculates slack and propagates downstream.
"""
from __future__ import annotations

import pytest

from conductor.impact import Schedule, Impact

from pathlib import Path as _P

ROOT = _P(__file__).resolve().parents[1]


def test_schedule_init():
    """test_schedule_init initializes schedule."""
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    assert schedule._milestones
    assert len(schedule._milestones) == 7


def test_schedule_get_milestone():
    """test_schedule_get_milestone gets milestone by ID."""
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    m = schedule.get_milestone("PO-1001-award")
    assert m["milestone"] == "PO-1001-award"


def test_schedule_get_dependency():
    """test_schedule_get_dependency gets dependency for milestone."""
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    dep = schedule.get_dependency("PO-1001-order")
    assert dep == "PO-1001-award"


def test_schedule_calculate_slack():
    """test_schedule_calculate_slack calculates slack for milestone."""
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    slack = schedule.calculate_slack("PO-1001-award", __import__("datetime").datetime.now())
    assert slack.days == 0


def test_schedule_get_downstream():
    """test_schedule_get_downstream gets downstream milestones."""
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    downstream = schedule.get_downstream("PO-1001-award")
    assert len(downstream) > 0


def test_schedule_get_all_downstream():
    """test_schedule_get_all_downstream gets all downstream milestones."""
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    all_downstream = schedule.get_all_downstream("PO-1001-award")
    assert len(all_downstream) >= len(schedule.get_downstream("PO-1001-award"))


def test_impact_analyze():
    """test_impact_analyze analyzes impact of milestone."""
    schedule = Schedule(str(ROOT / "tests/fixtures/conductor_watch/po_schedule/schedule.csv"))
    impact = Impact(schedule)
    analysis = impact.analyze("PO-1001-award")
    assert "milestone" in analysis
    assert "slack" in analysis
    assert "downstream_count" in analysis
    assert "downstream" in analysis


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
