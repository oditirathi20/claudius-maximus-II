"""The agent loop: pick next ready step, persist, execute, verify, persist.

Rule: a crash anywhere in this loop must be recoverable. On `resume`,
steps in `running` are re-checked against the ledger: if the side effect was
recorded, mark done; otherwise retry safely. See docs/conductor.md §5, §9.
"""
from __future__ import annotations


def run_job(job_id: str) -> None:
    """Run the loop until the job is done, waiting_human, or failed."""
    raise NotImplementedError


def resume(job_id: str) -> None:
    """Reload state from SQLite and continue without repeating side effects."""
    raise NotImplementedError
