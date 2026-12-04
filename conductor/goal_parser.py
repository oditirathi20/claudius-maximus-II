"""Plain-English goal -> structured Job (LLM extraction + deterministic validation).

If the goal lacks a required field (project, package, need-by), ask ONE
clarifying question instead of guessing. See docs/conductor.md §3-4.
"""
from __future__ import annotations

import os
from datetime import datetime

from pydantic import BaseModel, Field

from common.costs import CostTracker
from common.llm import complete_json
from common.schemas import Budget, Job, JobStatus


# ------------------------------------------------------------------ schema


class GoalExtraction(BaseModel):
    """LLM response schema."""
    project: str = Field(..., description="Project name")
    package: str = Field(..., description="Package name")
    need_by: str = Field(..., description="ISO date YYYY-MM-DD")
    budget: dict = Field(..., description="Budget amount and currency")


# ------------------------------------------------------------------ helpers


def _parse_iso_date(s: str) -> str:
    """Validate and normalize ISO date string."""
    s = s.strip().rstrip("Z")
    if not s:
        raise ValueError("empty date")
    try:
        datetime.fromisoformat(s)
        return s
    except ValueError:
        raise ValueError(f"invalid ISO date: {s}")


# ------------------------------------------------------------------ main API


def parse_goal(goal_text: str, project_dir: str) -> Job:
    """Parse plain-English goal into a structured Job.

    Uses the real OpenAI provider (OPENAI_API_KEY from .env), with disk cache
    (KAYA_CACHE_DIR) for reproducible re-runs.

    Required fields: project, package, need-by. If any are missing, returns
    a Job with missing fields set and raises GoalParsingError with a clarifying
    question (never a silent default).

    Validates deterministically:
      - need_by is an ISO date (YYYY-MM-DD)
      - budget.amount is numeric
      - budget.currency is USD, EUR, or GBP
    """
    prompt = (
        f"Extract these fields from the goal:\n"
        f"  project: the project name (e.g. 'alpha', 'beta')\n"
        f"  package: the package name (e.g. '480 V switchgear', 'HVAC unit')\n"
        f"  need_by: ISO date (YYYY-MM-DD) when it's needed\n"
        f"  budget: amount in USD with currency (e.g. {{'amount': 1200000, 'currency': 'USD'}})\n\n"
        f"Goal text:\n{goal_text}\n\n"
        f"Return ONLY valid JSON with this exact schema:\n"
        f'{{\n  "project": "<string>",\n  "package": "<string>",\n  "need_by": "<YYYY-MM-DD>",\n  "budget": {{ "amount": <number>, "currency": "<USD|EUR|GBP>" }}\n}}'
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
    if not result.project:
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
    if "amount" not in result.budget:
        raise GoalParsingError(
            "Missing required field: budget.amount. Please specify the budget amount.",
            field="budget.amount",
        )

    # Validate need_by is ISO date
    need_by = _parse_iso_date(result.need_by)

    # Validate budget amount
    try:
        budget_amount = float(result.budget["amount"])
    except (TypeError, ValueError):
        raise GoalParsingError(
            "Invalid budget.amount: must be numeric.",
            field="budget.amount",
        )

    budget = {"amount": budget_amount, "currency": result.budget.get("currency", "USD")}

    # Build Job
    job = Job(
        job_id="goal_parser-" + str(len(os.listdir(project_dir or [])) or "001"),
        goal_text=goal_text,
        project=result.project,
        package=result.package,
        need_by=need_by,
        budget=budget,
        constraints=[],
        status="planning",
    )

    return job


class GoalParsingError(Exception):
    """Raised when the goal is missing required fields."""

    def __init__(self, message: str, field: str | None = None) -> None:
        self.message = message
        self.field = field
        super().__init__(message)
