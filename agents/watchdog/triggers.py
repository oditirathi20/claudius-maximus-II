"""Deterministic triggers (thresholds configurable in .env):
vendor silent (N days after a request, N=3), ship date moved, submittal
approval stuck, factory milestone missed, slack shrinking (< 14 days),
document missing. See docs/delay_watchdog.md §4.
"""
from __future__ import annotations


def evaluate(job_id: str) -> list[dict]:
    """Run all triggers; return risk findings (each with evidence)."""
    raise NotImplementedError
