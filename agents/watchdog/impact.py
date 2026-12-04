"""Schedule slack and impact math — all date math in code, never the LLM.

Slack = need-by date minus forecast delivery date (including transit).
Simple dependency walk over the sample schedule to show downstream
milestones affected. Output: slack before/after the event, which
downstream milestones move. See docs/delay_watchdog.md §5.
"""
from __future__ import annotations


def slack(po_id: str, forecast_delivery: str, need_by: str) -> int:
    raise NotImplementedError


def downstream(milestone_id: str) -> list[str]:
    """Dependency walk: milestones that move if this one moves."""
    raise NotImplementedError
