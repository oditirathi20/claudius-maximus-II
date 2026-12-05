"""Regressions: resume after a kill, replanning keys, budget conflicts, vague wording."""
from common.schemas import Finding, Impact, Job, Step
from common.store import Store
from conductor import planner
from conductor.crosscheck import crosscheck
from conductor.executor import Executor


def test_interrupted_step_can_be_requeued(tmp_path) -> None:
    db = Store(str(tmp_path / "s.db"))
    db.save_job(Job(job_id="job-1", goal_text="g", status="running"))
    step = Step(step_id="step-x", job_id="job-1", name="n", idempotency_key="k")
    db.save_step(step)
    db.save_step(step.model_copy(update={"status": "running"}))
    executor = Executor.__new__(Executor)
    executor.db, executor.job_id = db, "job-1"
    executor.resume()
    assert db.get_step("step-x")["status"] == "pending"
    db.close()


def test_rejection_gives_rerun_steps_new_keys() -> None:
    job = Job(job_id="job-1", goal_text="g")
    old = [s.model_copy(update={"status": "done"}) for s in planner.plan(job)]
    again = planner.replan(job, "human rejected recommendation: x", existing=old)
    gate = next(s for s in again if s.step_id == "step-5-approval-request")
    assert gate.status == "pending" and gate.idempotency_key.endswith("#r1")
    third = planner.replan(job, "human rejected recommendation: y", existing=again)
    assert next(s for s in third if s.step_id == gate.step_id).idempotency_key.endswith("#r2")


def test_budget_conflict_once_per_bid() -> None:
    bid = Finding(finding_id="bl-rank-x", type="info", summary="s", status="verified", confidence=0.9,
                  vendor="x", rank=1, impact=Impact(cost_delta=1500.0))
    first = crosscheck([bid], budget=1000)
    assert sum("budget" in f.summary for f in first) == 1
    assert len(crosscheck(first, budget=1000)) == len(first)
    assert len(crosscheck([bid], budget=2000)) == 1


def test_job_settings_survive_resaving_the_row(tmp_path) -> None:
    db = Store(str(tmp_path / "j.db"))
    db.save_job(Job(job_id="job-1", goal_text="g", project="alpha", need_by="2027-03-15", budget={"amount": 5}))
    for status in ("running", "waiting_human", "done"):
        db.save_job({**db.get_job("job-1"), "status": status})
    row = db.get_job("job-1")
    assert row["status"] == "done" and row["need_by"] == "2027-03-15"
    assert row["params_json"]["budget"]["amount"] == 5 and "params_json" not in row["params_json"]
    db.close()
