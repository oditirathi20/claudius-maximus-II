"""LLM wrapper (fake provider and stubbed API), costs, confidence, action log."""
import pytest
from pydantic import BaseModel

from common import llm
from common.confidence import combine
from common.costs import CostTracker, price
from common.logging_utils import ActionLog


class Answer(BaseModel):
    value: int


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("KAYA_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("KAYA_MODEL", "gpt-4o-mini")
    monkeypatch.delenv("KAYA_PRICE_IN", raising=False)
    monkeypatch.delenv("KAYA_PRICE_OUT", raising=False)
    yield CostTracker(str(tmp_path / "calls.jsonl"))
    llm.set_fake(None)


def test_reask_once_then_succeed(env, monkeypatch) -> None:
    monkeypatch.setenv("KAYA_LLM_PROVIDER", "fake")
    replies = iter(["not json", {"value": 7}])
    llm.set_fake(lambda prompt, schema: next(replies))
    assert llm.complete_json("q", Answer, tracker=env).value == 7
    assert env.totals()["calls"] == 2


def test_invalid_twice_raises(env, monkeypatch) -> None:
    monkeypatch.setenv("KAYA_LLM_PROVIDER", "fake")
    llm.set_fake(lambda prompt, schema: {"wrong": 1})
    with pytest.raises(llm.LLMError):
        llm.complete_json("q", Answer, tracker=env)


def test_cache_hit_is_free(env, monkeypatch) -> None:
    monkeypatch.setenv("KAYA_LLM_PROVIDER", "openai")
    calls = []

    def stub(messages, model, timeout):
        calls.append(model)
        return '{"value": 3}', 1_000_000, 0

    monkeypatch.setattr(llm, "_call_openai", stub)
    for _ in range(2):
        assert llm.complete_json("q", Answer, tracker=env, job_id="job-001", agent="x").value == 3
    totals = env.totals("job-001")
    assert len(calls) == 1
    assert (totals["calls"], totals["cached_calls"]) == (2, 1)
    assert totals["cost_usd"] == pytest.approx(0.15)
    assert totals["by_agent"]["x"]["calls"] == 2


def test_price_unknown_model_is_flagged(env) -> None:
    assert price("gpt-4o-mini-2024-07-18", 1_000_000, 0) == pytest.approx(0.15)
    assert price("mystery", 10, 10) is None
    env.record("a", "j", model="mystery", tokens_in=10)
    assert env.totals()["unpriced_calls"] == 1


def test_confidence() -> None:
    assert combine(0.99, verified=False) == (0.3, "unverified")
    assert combine(0.8, verified=True)[1] == "verified"
    assert combine(0.8, verified=True, rules_agree=False)[1] == "needs_human"
    assert combine(0.5, verified=True, rules_agree=True)[0] == pytest.approx(0.65)
    assert combine(float("nan"), verified=True) == (0.0, "needs_human")


def test_action_log_survives_torn_line(tmp_path) -> None:
    path = tmp_path / "log.jsonl"
    log = ActionLog(str(path))
    log.log("call_specialist", "job-001", {"actor": "conductor", "step": 1})
    with path.open("a", encoding="utf-8") as fh:
        fh.write('{"ts": "torn')
    log.log("email_queued", "job-001", {"po": "PO-1"}, sim_time="2027-01-10")
    assert [e["kind"] for e in log.entries("job-001")] == ["call_specialist", "email_queued"]
    assert "[sim 2027-01-10]" in log.timeline("job-001")
    assert "Timeline for job-999 (0 entries):" in log.timeline("job-999")
