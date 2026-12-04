"""Plain-English goal -> structured Job (LLM extraction + deterministic validation).

If the goal lacks a required field (project, package, need-by), ask ONE
clarifying question instead of guessing. See docs/conductor.md §3-4.
"""
from __future__ import annotations

from common.schemas import Job


def parse_goal(goal_text: str, project_dir: str) -> Job:
    """TODO(goal_parser): LLM extracts fields into Job; validate deterministically."""
    raise NotImplementedError
