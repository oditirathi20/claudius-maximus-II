"""Events for watchdog.

Provides deterministic event replay for simulation.
"""
from __future__ import annotations
from typing import Any
from pathlib import Path
from datetime import datetime

import json


class Event:
    """Represents a simulation event."""

    def __init__(
        self,
        event_id: str,
        sim_time: str,
        event_type: str,
        po: str,
        payload: dict,
    ) -> None:
        """Initialize event.

        Args:
            event_id: Unique event ID
            sim_time: Simulated time as ISO format string
            event_type: Event type
            po: PO ID
            payload: Event payload
        """
        self.event_id = event_id
        self.sim_time = sim_time
        self.event_type = event_type
        self.po = po
        self.payload = payload
        self._dt = datetime.fromisoformat(sim_time)

    def to_dict(self) -> dict[str, Any]:
        """Convert event to dictionary.

        Returns:
            Event as dictionary
        """
        return {
            "event_id": self.event_id,
            "sim_time": self.sim_time,
            "type": self.event_type,
            "po": self.po,
            "payload": self.payload,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Event":
        """Create event from dictionary.

        Args:
            d: Dictionary to create event from

        Returns:
            Event
        """
        return cls(
            event_id=d["event_id"],
            sim_time=d["sim_time"],
            event_type=d["type"],
            po=d["po"],
            payload=d["payload"],
        )

    def dt(self) -> datetime:
        """Get event datetime."""
        return self._dt


class Events:
    """Event management for simulation."""

    def __init__(self, events_file: str | Path) -> None:
        """Initialize events from file.

        Args:
            events_file: Path to events JSON file
        """
        self._events_file = events_file
        self._events: list[Event] = []
        self._load()

    def _load(self) -> None:
        """Load events from file."""
        with Path(self._events_file).open() as f:
            data = json.load(f)
        self._events = [Event.from_dict(e) for e in data["events"]]

    def replay(self, clock) -> list[dict]:
        """Replay events in order.

        Args:
            clock: Clock object for time advancement

        Returns:
            List of replayed events
        """
        clock.set(clock.parse(self._events[0].sim_time))
        replayed = []
        for event in self._events:
            clock.advance(event.dt() - clock.now())
            replayed.append(event.to_dict())
        return replayed

    def get_events(self) -> list[dict]:
        """Get all events.

        Returns:
            List of events as dictionaries
        """
        return [e.to_dict() for e in self._events]


if __name__ == "__main__":
    # Example usage
    print("events.py - events for watchdog")
    print("Usage: python -m conductor.events")
