"""Final PM-facing report: plan, per-step results, findings (all with
evidence), conflicts and how they were resolved, recommendation, decisions
needed, link to full log. See docs/conductor.md §3.
"""
from __future__ import annotations

from common.schemas import JobReport


def build(job_id: str) -> JobReport:
    """TODO(report): assemble from SQLite state; never include unverified
    findings as fact (mark them or drop them)."""
    raise NotImplementedError
