"""Action log: JSONL of every step, specialist call, approval, email, state save.

Includes `sim_time` for watchdog events. Readable timeline renderer for the
UI and demo. See docs/shared_infrastructure.md §9.
"""
from __future__ import annotations


class ActionLog:
    """TODO(logging): append JSONL entries; render a human-readable timeline."""

    def __init__(self, path: str) -> None:
        raise NotImplementedError

    def log(self, kind: str, job_id: str, detail: dict, sim_time: str | None = None) -> None:
        raise NotImplementedError

    def timeline(self, job_id: str) -> str:
        """Readable timeline for CLI/UI."""
        raise NotImplementedError
