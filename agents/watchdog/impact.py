"""Schedule slack and impact math — all date math in code, never the LLM.

Slack = need-by date minus forecast delivery date (including transit). A
dependency walk over the schedule shows which milestones move.
See docs/delay_watchdog.md §5.
"""
from __future__ import annotations

from datetime import timedelta

from .clock import day


def delivery_date(ship_date: str, transit_days: int) -> str:
    return (day(ship_date) + timedelta(days=transit_days)).isoformat()


def slack(po_id: str, forecast_delivery: str, need_by: str) -> int:
    """Days to spare; negative means late."""
    return (day(need_by) - day(forecast_delivery)).days


def downstream(milestone_id: str, schedule: dict[str, dict]) -> list[str]:
    """Milestones depending on this one, in dependency order."""
    if milestone_id not in schedule:
        return []
    affected = {milestone_id}
    while True:
        more = {n for n, m in schedule.items() if n not in affected and affected & set(m["depends_on"])}
        if not more:
            break
        affected |= more
    if affected & set(schedule[milestone_id]["depends_on"]):
        raise ValueError(f"schedule has a dependency cycle through {milestone_id}")
    order: list[str] = []
    pending = affected - {milestone_id}
    while pending:
        ready = sorted(n for n in pending if not pending & set(schedule[n]["depends_on"]))
        if not ready:
            raise ValueError(f"schedule has a dependency cycle among {sorted(pending)}")
        order += ready
        pending -= set(ready)
    return order


def shifted(milestone_id: str, delivery: str, schedule: dict[str, dict]) -> list[dict]:
    """Milestones that move if the material for `milestone_id` lands on `delivery`.

    A milestone cannot start before its delivery or before its dependencies end;
    durations stay the same.
    """
    if milestone_id not in schedule:
        return []
    new_end: dict[str, object] = {}
    moves = []
    for name in [milestone_id, *downstream(milestone_id, schedule)]:
        m = schedule[name]
        start = day(m["start"])
        bounds = [start] + [new_end[d] for d in m["depends_on"] if d in new_end]
        if name == milestone_id:
            bounds.append(day(delivery))
        shift = (max(bounds) - start).days
        new_end[name] = day(m["end"]) + timedelta(days=shift)
        if shift:
            moves.append({"milestone": name, "shift_days": shift, "old_end": m["end"], "new_end": new_end[name].isoformat()})
    return moves
