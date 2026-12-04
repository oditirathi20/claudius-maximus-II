"""Schema smoke tests. Schemas are frozen (docs/shared_infrastructure.md §1):
keep them honest — any change requires a joint decision in docs/decisions.md.
"""
import pytest
from pydantic import ValidationError

from common.schemas import (
    Budget,
    Event,
    Evidence,
    Finding,
    Job,
    Step,
)


def test_finding_and_evidence() -> None:
    f = Finding(
        finding_id="bl-0001",
        type="exclusion",
        summary="Startup and commissioning excluded",
        status="unverified",
        confidence=0.9,
        evidence=[
            Evidence(doc_id="bidB.pdf", page=4, quote="Startup and commissioning by others.")
        ],
    )
    assert f.evidence[0].verified is False


def test_bad_finding_type_rejected() -> None:
    with pytest.raises(ValidationError):
        Finding(
            finding_id="bl-0002",
            type="bogus",
            summary="s",
            status="verified",
            confidence=0.5,
            evidence=[],
        )


def test_job_defaults() -> None:
    j = Job(
        job_id="job-001",
        goal_text="Award the 480 V switchgear package for Project Alpha by 2027-03-15",
        project="alpha",
        need_by="2027-03-15",
        budget=Budget(amount=1_200_000),
    )
    assert j.status == "planning"
    assert j.budget.currency == "USD"


def test_step_defaults() -> None:
    s = Step(step_id="step-001", job_id="job-001", name="ingest_documents")
    assert s.status == "pending"
    assert s.depends_on == []


def test_event_defaults() -> None:
    e = Event(event_id="ev-001", sim_time="2027-01-10", po="PO-1001")
    assert e.type == "none"
    assert e.payload == {}
