"""Goal parser: plain English -> Job, with a SCRIPTED model reply per test.

These check the deterministic validation around the model, not the model.
"""
import pytest

from common import llm
from conductor.goal_parser import GoalParsingError, parse_goal

GOOD = {
    "project": "alpha",
    "package": "480 V switchgear",
    "need_by": "2027-03-15",
    "budget": {"amount": 1200000, "currency": "USD"},
}


@pytest.fixture()
def reply(tmp_path, monkeypatch):
    monkeypatch.setenv("KAYA_LLM_PROVIDER", "fake")
    monkeypatch.setenv("KAYA_COSTS_PATH", str(tmp_path / "calls.jsonl"))

    def parse(**changes):
        llm.set_fake(lambda prompt, schema: {**GOOD, **changes})
        return parse_goal("Award the 480 V switchgear package for Project Alpha", str(tmp_path))

    yield parse
    llm.set_fake(None)


def test_complete_goal(reply) -> None:
    job = reply()
    assert (job.project, job.need_by, job.status) == ("alpha", "2027-03-15", "planning")
    assert job.budget.amount == 1200000 and job.budget.currency == "USD"


@pytest.mark.parametrize("field", ["project", "package", "need_by"])
def test_missing_fields_raise_error(reply, field) -> None:
    with pytest.raises(GoalParsingError) as exc:
        reply(**{field: ""})
    assert exc.value.field == field


def test_invalid_date_raises_error(reply) -> None:
    with pytest.raises(ValueError, match="date"):
        reply(need_by="next March")


@pytest.mark.parametrize("budget", [{}, {"amount": "abc"}])
def test_invalid_budget_raises_error(reply, budget) -> None:
    with pytest.raises(GoalParsingError):
        reply(budget=budget)
