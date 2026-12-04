"""Response ladder: 1) status request to vendor, 2) reminder, 3) escalation
to the project manager, 4) propose an alternative (ask the human).

Policy: status request, reminder and PM escalation go to the mock outbox
automatically. Anything about price, fees, order or schedule changes needs
approval. See docs/delay_watchdog.md §6.
"""
from __future__ import annotations

import re

from .drafts import PM

LADDER = ("status_request", "reminder", "escalation", "alternative")
_PLANS: dict[str, tuple[str, ...]] = {
    "vendor_silent": LADDER,
    "document_missing": LADDER,
    "milestone_missed": LADDER,
    "ship_date_moved": ("status_request",),
    "slack_shrinking": ("escalation", "expedite_request"),
}
_IMMEDIATE = {"slack_shrinking"}  # all of its steps are raised at once
_COMMITMENT = re.compile(r"expedit|\bfees?\b|\bprice|\bcost|\$|change order|cancel|reschedul|\bpay", re.I)


def plan(trigger: str) -> tuple[str, ...]:
    return _PLANS.get(trigger, ("escalation",))


def next_steps(trigger: str, done: dict[str, str], days_since_last: int | None, wait_days: int) -> list[str]:
    """Steps to take now, given steps already done for this occurrence."""
    remaining = [s for s in plan(trigger) if s not in done]
    if not remaining:
        return []
    if trigger in _IMMEDIATE:
        return remaining
    if days_since_last is None or days_since_last >= wait_days:
        return remaining[:1]
    return []


def requires_approval(step: str, message: dict) -> bool:
    if step in ("alternative", "expedite_request"):
        return True
    if message["to"] == PM:
        return False
    # Safety net for anything going outside the company; the quoted records are not our words.
    own_words = message["subject"] + "\n" + message["body"].split("\nRecords used:")[0]
    return bool(_COMMITMENT.search(own_words))
