"""Simulated clock: single source of time for the demo.

`advance_clock(days)` processes events with sim_time <= now. Scenarios are
replayable and deterministic. See docs/delay_watchdog.md §9.
"""
from __future__ import annotations

from datetime import date, timedelta


def day(text: str) -> date:
    """Date part of an ISO date or datetime."""
    return date.fromisoformat(str(text).strip()[:10])


class SimClock:
    def __init__(self, start: date) -> None:
        self._now = start

    def now(self) -> date:
        return self._now

    def advance(self, days: int) -> None:
        if days < 0:
            raise ValueError("the clock cannot go backwards")
        self._now += timedelta(days=days)
