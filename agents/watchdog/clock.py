"""Simulated clock: single source of time for the demo.

`advance_clock(days)` processes events with sim_time <= now. Scenarios are
replayable and deterministic (fixed seed). See docs/delay_watchdog.md §9.
"""
from __future__ import annotations

from datetime import date


class SimClock:
    """TODO(clock): start date + advance(days); process due events."""

    def __init__(self, start: date) -> None:
        raise NotImplementedError

    def now(self) -> date:
        raise NotImplementedError

    def advance(self, days: int) -> None:
        raise NotImplementedError
