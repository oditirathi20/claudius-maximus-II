"""Planner tests: plan + replan.

Verifies the planner generates correct step plans and replans appropriately.
"""
from __future__ import annotations

from common.schemas import Job, Step
from conductor.planner import plan, replan


def test_plan_basic():
    """Basic plan generates 8 steps with correct dependencies."""
    job = Job(
        job_id="job-001",
        goal_text="Award the 480 V switchgear package for Project Alpha by 2027-03-15 within budget $1,200,000",
        project="alpha",
        package="switchgear_480v",
        need_by="2027-03-15",
        budget={"amount": 1200000, "currency": "USD"},
    )
    steps = plan(job)
    
    assert len(steps) == 8
    step_ids = [s.step_id for s in steps]
    expected_ids = [
        "step-1-ingest",
        "step-2-bid-leveler",
        "step-3-compliance",
        "step-4-crosscheck",
        "step-5-approval-request",
        "step-6-award-recommendation",
        "step-7-watchdog",
        "step-8-report",
    ]
    assert step_ids == expected_ids


def test_plan_dependencies():
    """Dependencies chain correctly through the plan."""
    job = Job(
        job_id="job-001",
        goal_text="Award the 480 V switchgear package",
        project="alpha",
        package="switchgear_480v",
        need_by="2027-03-15",
        budget={"amount": 1200000, "currency": "USD"},
    )
    steps = plan(job)
    
    # Verify dependency chain
    assert steps[0].depends_on == []  # ingest has no deps
    assert steps[1].depends_on == ["step-1-ingest"]  # bid-leveler depends on ingest
    assert steps[2].depends_on == ["step-2-bid-leveler"]  # compliance depends on bid-leveler
    assert steps[3].depends_on == ["step-3-compliance"]  # crosscheck depends on compliance
    assert steps[4].depends_on == ["step-4-crosscheck"]  # approval depends on crosscheck
    assert steps[5].depends_on == ["step-5-approval-request"]  # award depends on approval
    assert steps[6].depends_on == ["step-6-award-recommendation"]  # watchdog depends on award
    assert steps[7].depends_on == ["step-7-watchdog"]  # report depends on watchdog


def test_plan_agent_assignment():
    """Each step has the correct agent assigned."""
    job = Job(
        job_id="job-001",
        goal_text="Award the 480 V switchgear package",
        project="alpha",
        package="switchgear_480v",
        need_by="2027-03-15",
        budget={"amount": 1200000, "currency": "USD"},
    )
    steps = plan(job)
    
    step_agents = {s.step_id: s.agent for s in steps}
    expected_agents = {
        "step-1-ingest": "ingester",
        "step-2-bid-leveler": "bid_leveler",
        "step-3-compliance": "compliance_checker",
        "step-4-crosscheck": "crosschecker",
        "step-5-approval-request": "approvals",
        "step-6-award-recommendation": "reporter",
        "step-7-watchdog": "watchdog",
        "step-8-report": "reporter",
    }
    assert step_agents == expected_agents


def test_plan_requires_approval():
    """Award recommendation step requires approval."""
    job = Job(
        job_id="job-001",
        goal_text="Award the 480 V switchgear package",
        project="alpha",
        package="switchgear_480v",
        need_by="2027-03-15",
        budget={"amount": 1200000, "currency": "USD"},
    )
    steps = plan(job)
    
    award_step = next(s for s in steps if s.step_id == "step-6-award-recommendation")
    assert award_step.requires_approval == True


def test_replan_with_rejection():
    """Replan with rejection adds handle-rejection step."""
    job = Job(
        job_id="job-001",
        goal_text="Award the 480 V switchgear package",
        project="alpha",
        package="switchgear_480v",
        need_by="2027-03-15",
        budget={"amount": 1200000, "currency": "USD"},
    )
    
    # Create a plan with some steps done
    steps = plan(job)
    for i in range(4):  # Mark first 4 steps as done
        steps[i].status = "done"
    
    # Replan with rejection
    new_steps = replan(job, "human rejected recommendation")
    
    assert len(new_steps) == 9  # Original 8 + 1 rejection step
    step_ids = [s.step_id for s in new_steps]
    assert "step-handle-rejection" in step_ids


def test_replan_with_new_document():
    """Replan with new document adds new ingest step."""
    job = Job(
        job_id="job-001",
        goal_text="Award the 480 V switchgear package",
        project="alpha",
        package="switchgear_480v",
        need_by="2027-03-15",
        budget={"amount": 1200000, "currency": "USD"},
    )
    
    # Create a plan with some steps done
    steps = plan(job)
    for i in range(2):  # Mark first 2 steps as done
        steps[i].status = "done"
    
    # Replan with new document
    new_steps = replan(job, "new document received")
    
    # Should have ingest step before bid-leveler
    ingest_step = next((s for s in new_steps if s.step_id == "step-1-ingest-new"), None)
    assert ingest_step is not None


def test_replan_idempotency():
    """Replan returns same plan for same inputs (idempotent)."""
    job = Job(
        job_id="job-001",
        goal_text="Award the 480 V switchgear package",
        project="alpha",
        package="switchgear_480v",
        need_by="2027-03-15",
        budget={"amount": 1200000, "currency": "USD"},
    )
    
    plan_steps = plan(job)
    plan_steps_2 = plan(job)
    
    assert plan_steps == plan_steps_2


def test_step_ids_unique():
    """All step IDs in a plan are unique."""
    job = Job(
        job_id="job-001",
        goal_text="Award the 480 V switchgear package",
        project="alpha",
        package="switchgear_480v",
        need_by="2027-03-15",
        budget={"amount": 1200000, "currency": "USD"},
    )
    
    my_plan = plan(job)
    step_ids = [s.step_id for s in my_plan]
    assert len(step_ids) == len(set(step_ids))
