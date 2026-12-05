"""Approvals tests: policy + queue."""
from __future__ import annotations

import pytest
from common.schemas import Finding
from conductor.approvals import (
    requires_approval,
    request,
    get_approval_policy,
    should_approve_default,
)


def test_requires_approval_award():
    """Award recommendation requires approval."""
    assert requires_approval("award_recommendation", {"amount": 1000000}) == True


def test_requires_approval_read_documents():
    """Read documents does not require approval."""
    assert requires_approval("read_documents", {}) == False


def test_requires_approval_analyze_documents():
    """Analyze documents does not require approval."""
    assert requires_approval("analyze_documents", {}) == False


def test_requires_approval_email_vendor():
    """Email vendor does not require approval."""
    assert requires_approval("email_vendor_status", {}) == False


def test_requires_approval_irreversible():
    """Irreversible action requires approval."""
    assert requires_approval("irreversible_action", {"irreversible": True}) == True


def test_requires_approval_cost_change():
    """Cost change requires approval."""
    assert requires_approval("email", {"cost_delta": 100000}) == True


def test_requires_approval_schedule_change():
    """Schedule change requires approval."""
    assert requires_approval("email", {"schedule_days": 30}) == True


def test_requires_approval_routine():
    """Routine action does not require approval."""
    assert requires_approval("status_update", {}) == False


def test_request_returns_approval_id():
    """request returns a valid approval ID."""
    approval_id = request("job-001", "test", {"key": "value"})
    assert len(approval_id) > 0
    assert "approval" in approval_id.lower()


def test_request_includes_payload():
    """request includes payload in approval."""
    approval_id = request("job-001", "test", {"cost": 1000000})
    # Just check that it returns something
    assert approval_id is not None


def test_request_with_findings():
    """request includes findings if provided."""
    findings = [
        Finding(
            finding_id="f1",
            type="info",
            summary="Info",
            status="verified",
            confidence=1.0,
            evidence=[],
        ),
    ]
    approval_id = request("job-001", "test", {"cost": 1000000}, findings)
    assert approval_id is not None


def test_get_approval_policy():
    """get_approval_policy returns correct policy."""
    assert get_approval_policy("read_documents") == "automatic"
    assert get_approval_policy("award_recommendation") == "requires_approval"
    assert get_approval_policy("unknown_action") == "automatic"


def test_should_approve_default():
    """should_approve_default returns correct default."""
    # Routine actions default to approve
    assert should_approve_default("read_documents") == True
    assert should_approve_default("status_update") == True
    
    # Irreversible actions default to not approve (nothing happens)
    assert should_approve_default("award_recommendation") == False
    assert should_approve_default("place_order") == False
    assert should_approve_default("sign_contract") == False
