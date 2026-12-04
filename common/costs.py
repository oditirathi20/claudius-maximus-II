"""Cost/latency accounting per call, per specialist, per job, per run.

`eval/report.md` and the README quote these numbers.
See docs/shared_infrastructure.md §6.
"""
from __future__ import annotations


class CostTracker:
    """TODO(costs): record per-call tokens/cost/latency; aggregate by
    agent, job, and run."""

    def record(self, agent: str, job_id: str, call_id: str) -> None:
        raise NotImplementedError

    def totals(self, job_id: str | None = None) -> dict:
        """Per-agent/per-job/per-run cost, tokens, and latency."""
        raise NotImplementedError
