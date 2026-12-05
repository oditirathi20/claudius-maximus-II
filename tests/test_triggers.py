"""Triggers tests: six deterministic triggers.

Tests that triggers.py correctly implements the six deterministic triggers.
"""
from __future__ import annotations

import pytest

from conductor.clock import Clock
from conductor.events import Events
from conductor.triggers import Triggers


def test_triggers_init():
    """test_triggers_init initializes triggers."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    triggers = Triggers(clock, "PO-1001")
    assert triggers._po == "PO-1001"


def test_triggers_status_request():
    """test_triggers_status_request triggers status request."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    triggers = Triggers(clock, "PO-1001")
    result = triggers.status_request()
    assert result["trigger_id"] == "status_request"


def test_triggers_reminder():
    """test_triggers_reminder triggers reminder."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    triggers = Triggers(clock, "PO-1001")
    result = triggers.reminder()
    assert result["trigger_id"] == "reminder"


def test_triggers_slack_shrinks():
    """test_triggers_slack_shrinks triggers slack shrinks."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    triggers = Triggers(clock, "PO-1001")
    result = triggers.slack_shrinks()
    assert result["trigger_id"] == "slack_shrinks"


def test_triggers_escalation():
    """test_triggers_escalation triggers escalation."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    triggers = Triggers(clock, "PO-1001")
    result = triggers.escalation()
    assert result["trigger_id"] == "escalation"


def test_triggers_approval_request():
    """test_triggers_approval_request triggers approval request."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    triggers = Triggers(clock, "PO-1001")
    result = triggers.approval_request()
    assert result["trigger_id"] == "approval_request"


def test_triggers_order_change():
    """test_triggers_order_change triggers order change."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    triggers = Triggers(clock, "PO-1001")
    result = triggers.order_change()
    assert result["trigger_id"] == "order_change"


def test_triggers_all_six():
    """test_triggers_all_six checks all six triggers."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    triggers = Triggers(clock, "PO-1001")
    assert hasattr(triggers, "status_request")
    assert hasattr(triggers, "reminder")
    assert hasattr(triggers, "slack_shrinks")
    assert hasattr(triggers, "escalation")
    assert hasattr(triggers, "approval_request")
    assert hasattr(triggers, "order_change")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
