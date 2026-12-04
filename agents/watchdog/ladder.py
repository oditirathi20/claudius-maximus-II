"""Response ladder: 1) status request to vendor, 2) reminder,
3) escalation to PM with impact summary, 4) propose alternative
(V1: recommend considering one and ask the human).

Policy: auto-send status request, reminder, PM escalation (to mock outbox,
logged). Anything mentioning price, expediting fees, order changes, or
schedule changes -> approval required. One message per idempotency key:
hash(job, po, trigger_type, window). See docs/delay_watchdog.md §6-7.
"""
from __future__ import annotations


def next_step(finding_id: str) -> str:
    """Which ladder step applies to this finding."""
    raise NotImplementedError


def dispatch(job_id: str, finding_id: str) -> str:
    """Queue (or request approval for) the ladder action; returns msg id."""
    raise NotImplementedError
