"""Clock and events tests: simulated time, deterministic replay.

Tests that clock.py and events.py correctly handle time and event replay.
"""
from __future__ import annotations

import pytest

from conductor.clock import Clock
from conductor.events import Event, Events

from pathlib import Path as _P

ROOT = _P(__file__).resolve().parents[1]


def test_clock_init():
    """test_clock_init initializes clock with seed and start time."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    assert clock.now().year == 2027
    assert clock.now().month == 1
    assert clock.now().day == 10


def test_clock_advance():
    """test_clock_advance advances time by delta."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    new_time = clock.advance(__import__("datetime").timedelta(days=1))
    assert new_time.day == 11


def test_clock_next_second():
    """test_clock_next_second advances by one second."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    new_time = clock.next_second()
    assert new_time.hour == 0
    assert new_time.minute == 0
    assert new_time.second == 1


def test_clock_next_day():
    """test_clock_next_day advances by one day."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    new_time = clock.next_day()
    assert new_time.day == 11


def test_clock_next_week():
    """test_clock_next_week advances by one week."""
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    new_time = clock.next_week()
    assert new_time.day == 17


def test_event_from_dict():
    """test_event_from_dict creates event from dictionary."""
    d = {
        "event_id": "ev-001",
        "sim_time": "2027-01-10T00:00:00",
        "type": "none",
        "po": "PO-1001",
        "payload": {},
    }
    event = Event.from_dict(d)
    assert event.event_id == "ev-001"
    assert event.event_type == "none"
    assert event.po == "PO-1001"


def test_event_to_dict():
    """test_event_to_dict converts event to dictionary."""
    event = Event(
        event_id="ev-001",
        sim_time="2027-01-10T00:00:00",
        event_type="none",
        po="PO-1001",
        payload={},
    )
    d = event.to_dict()
    assert d["event_id"] == "ev-001"
    assert d["type"] == "none"


def test_events_replay():
    """test_events_replay replays events in order."""
    events = Events(str(ROOT / "tests/fixtures/conductor_watch/events/s3_silent_vendor.json"))
    clock = Clock(seed=42, start="2027-01-10T00:00:00")
    replayed = events.replay(clock)
    assert len(replayed) == 10
    assert replayed[0]["event_id"] == "ev-001"
    assert replayed[-1]["event_id"] == "ev-010"


def test_events_deterministic():
    """test_events_deterministic ensures deterministic replay."""
    events = Events(str(ROOT / "tests/fixtures/conductor_watch/events/s3_silent_vendor.json"))
    clock1 = Clock(seed=42, start="2027-01-10T00:00:00")
    clock2 = Clock(seed=42, start="2027-01-10T00:00:00")
    replayed1 = events.replay(clock1)
    replayed2 = events.replay(clock2)
    assert replayed1 == replayed2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
