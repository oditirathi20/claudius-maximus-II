"""Plain-English goal -> structured Job (LLM extraction + deterministic validation).

If the goal lacks a required field (project, package, need-by), ask ONE
clarifying question instead of guessing. ``budget`` is optional.
See docs/conductor.md §3-4.
"""
from __future__ import annotations

import hashlib
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from common.llm import complete_json
from common.schemas import Job


# ------------------------------------------------------------------ schema


class GoalExtraction(BaseModel):
    """LLM response schema. Budget is optional."""

    project: str = Field(..., description="Project name")
    package: str = Field(..., description="Package name")
    need_by: str = Field(..., description="ISO date YYYY-MM-DD")
    budget: dict | None = Field(default=None, description="Optional amount and currency")

    @field_validator("budget", mode="before")
    @classmethod
    def _coerce_empty_budget(cls, v):
        if v == "" or v is False:
            return None
        return v


# ------------------------------------------------------------------ helpers


def _parse_iso_date(s: str) -> str:
    """Validate and normalize ISO date string."""
    s = (s or "").strip().rstrip("Z")
    if not s:
        raise ValueError("empty date")
    try:
        datetime.fromisoformat(s)
        return s
    except ValueError:
        raise ValueError(f"invalid ISO date: {s}")


def _normalise_project(value: str) -> str:
    name = (value or "").strip()
    if name.lower().startswith("project "):
        name = name.split(" ", 1)[1].strip()
    return name


def job_id_for(goal_text: str) -> str:
    """Deterministic job id from the goal text (resume-safe)."""
    return "job-" + hashlib.sha256(goal_text.encode("utf-8")).hexdigest()[:8]


# ------------------------------------------------------------------ main API


def parse_goal(goal_text: str, project_dir: str | None = None) -> Job:
    """Parse plain-English goal into a structured Job.

    Uses the configured model provider (cloud OpenAI or local OpenAI-compatible
    server), with disk cache (KAYA_CACHE_DIR) for reproducible re-runs.

    Required fields: project, package, need-by. If any are missing, raises
    GoalParsingError with the missing field (never a silent default).
    ``project_dir`` is accepted for API compatibility; the CLI owns the
    default (``./data/project_<project>``).
    """
    prompt = (
        f"Extract these fields from the goal:\n"
        f"  project: the project name (e.g. 'alpha', 'beta')\n"
        f"  package: the package name (e.g. '480 V switchgear', 'HVAC unit')\n"
        f"  need_by: ISO date (YYYY-MM-DD) when it's needed\n"
        f"  budget: OPTIONAL amount and currency, e.g. {{'amount': 1200000, 'currency': 'USD'}}.\n"
        f"          Use null when the goal states no budget.\n\n"
        f"Goal text:\n{goal_text}\n\n"
        f"Return ONLY valid JSON with this exact schema:\n"
        f'{{\n  "project": "<string>",\n  "package": "<string>",\n  "need_by": "<YYYY-MM-DD>",\n'
        f'  "budget": {{ "amount": <number>, "currency": "<USD|EUR|GBP>" }} | null\n}}'
    )

    try:
        result = complete_json(
            prompt,
            GoalExtraction,
            job_id="goal_parser",
            agent="conductor",
            timeout=30.0,
            max_retries=2,
            backoff=0.2,
        )
    except RuntimeError as e:
        raise RuntimeError(f"LLM extraction failed: {e}") from e

    # Validate required fields
    project = _normalise_project(result.project)
    if not project:
        raise GoalParsingError(
            "Missing required field: project. Please specify the project name.",
            field="project",
        )
    if not result.package:
        raise GoalParsingError(
            "Missing required field: package. Please specify the package name.",
            field="package",
        )
    if not result.need_by:
        raise GoalParsingError(
            "Missing required field: need_by. Please specify an ISO date (YYYY-MM-DD).",
            field="need_by",
        )

    need_by = _parse_iso_date(result.need_by)

    # Budget is optional. Reject a malformed amount when one was supplied.
    budget = None
    if result.budget:
        if "amount" not in result.budget:
            raise GoalParsingError(
                "Invalid budget: amount is required when a budget is given.",
                field="budget.amount",
            )
        try:
            budget_amount = float(result.budget["amount"])
        except (TypeError, ValueError):
            raise GoalParsingError(
                "Invalid budget.amount: must be numeric.",
                field="budget.amount",
            )
        budget = {
            "amount": budget_amount,
            "currency": result.budget.get("currency", "USD"),
        }

    return Job(
        job_id=job_id_for(goal_text),
        goal_text=goal_text,
        project=project,
        package=result.package.strip(),
        need_by=need_by,
        budget=budget,
        constraints=[],
        status="planning",
    )


class GoalParsingError(Exception):
    """Raised when the goal is missing required fields."""

    def __init__(self, message: str, field: str | None = None) -> None:
        self.message = message
        self.field = field
        super().__init__(message)
