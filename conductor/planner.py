"""Plan generation and replanning.

Produces ordered steps with dependencies; stored in SQLite; replans when a
step fails or new information arrives. See docs/conductor.md §4, §6.
"""
from __future__ import annotations

from common.schemas import Job, Step


def plan(job: Job) -> list[Step]:
    """Generate the initial step plan for a job."""
    raise NotImplementedError


def replan(job: Job, reason: str) -> list[Step]:
    """Replan after a failure or new information (e.g. human rejection)."""
    raise NotImplementedError
