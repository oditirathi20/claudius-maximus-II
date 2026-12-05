"""Cross-check tests: conflicts, never average."""
from __future__ import annotations

import pytest
from common.schemas import Finding, Evidence, Impact
from conductor.crosscheck import crosscheck, has_conflicts, get_conflicts, get_unverified_findings


def test_basic_crosscheck():
    """crosscheck returns findings including new conflicts."""
    findings = [
        Finding(
            finding_id="f1",
            type="info",
            summary="Info finding",
            status="verified",
            confidence=0.9,
            evidence=[],
        ),
    ]
    
    result = crosscheck(findings)
    assert len(result) == 1
    assert result[0].finding_id == "f1"


def test_conflict_on_different_values():
    """Cross-check detects conflicts when specialists cite different values."""
    findings = [
        Finding(
            finding_id="f1",
            type="info",
            summary="Total cost",
            status="verified",
            confidence=1.0,
            evidence=[Evidence(doc_id="bidA", page=1, quote="Cost: $1000000")],
            impact=Impact(cost_delta=1000000, currency="USD"),
        ),
        Finding(
            finding_id="f2",
            type="info",
            summary="Total cost",
            status="verified",
            confidence=1.0,
            evidence=[Evidence(doc_id="bidB", page=1, quote="Cost: $1200000")],
            impact=Impact(cost_delta=1200000, currency="USD"),
        ),
    ]
    
    result = crosscheck(findings)
    
    # Should have added a conflict finding
    conflict_findings = [f for f in result if f.type == "conflict"]
    assert len(conflict_findings) >= 1
    assert "different values" in conflict_findings[0].summary.lower()


def test_conflict_on_blocking_deviation():
    """Cross-check detects conflicts when cheapest bid has blocking deviation."""
    findings = [
        Finding(
            finding_id="f1",
            type="deviation",
            summary="Bid A missing required certification",
            status="verified",
            confidence=1.0,
            evidence=[Evidence(doc_id="bidA", page=5, quote="Missing ISO 9001")],
            impact=Impact(cost_delta=50000, currency="USD"),  # Re-pricing cost
        ),
    ]
    
    result = crosscheck(findings)
    
    # Should have added a conflict finding
    conflict_findings = [f for f in result if f.type == "conflict"]
    assert len(conflict_findings) >= 1
    assert "blocking deviation" in conflict_findings[0].summary.lower()


def test_no_conflict_on_same_values():
    """No conflict when specialists agree on values."""
    findings = [
        Finding(
            finding_id="f1",
            type="info",
            summary="Total cost",
            status="verified",
            confidence=1.0,
            evidence=[],
            impact=Impact(cost_delta=1000000, currency="USD"),
        ),
        Finding(
            finding_id="f2",
            type="info",
            summary="Total cost",
            status="verified",
            confidence=1.0,
            evidence=[],
            impact=Impact(cost_delta=1000000, currency="USD"),
        ),
    ]
    
    result = crosscheck(findings)
    
    # Should NOT add a conflict finding
    conflict_findings = [f for f in result if f.type == "conflict"]
    assert len(conflict_findings) == 0


def test_unverified_findings_not_used():
    """Findings with status != verified are not used for cross-checking."""
    findings = [
        Finding(
            finding_id="f1",
            type="info",
            summary="Total cost",
            status="unverified",  # Not verified
            confidence=0.5,
            evidence=[],
            impact=Impact(cost_delta=1000000, currency="USD"),
        ),
        Finding(
            finding_id="f2",
            type="info",
            summary="Total cost",
            status="verified",
            confidence=1.0,
            evidence=[],
            impact=Impact(cost_delta=1200000, currency="USD"),
        ),
    ]
    
    result = crosscheck(findings)
    
    # Should NOT add a conflict since f1 is unverified
    conflict_findings = [f for f in result if f.type == "conflict"]
    assert len(conflict_findings) == 0


def test_has_conflicts():
    """has_conflicts returns True if any finding is a conflict."""
    findings = [
        Finding(
            finding_id="f1",
            type="info",
            summary="Info",
            status="verified",
            confidence=1.0,
            evidence=[],
        ),
        Finding(
            finding_id="f2",
            type="conflict",
            summary="Conflict",
            status="unverified",
            confidence=1.0,
            evidence=[],
        ),
    ]
    
    assert has_conflicts(findings) == True


def test_get_conflicts():
    """get_conflicts returns all conflict findings."""
    findings = [
        Finding(
            finding_id="f1",
            type="info",
            summary="Info",
            status="verified",
            confidence=1.0,
            evidence=[],
        ),
        Finding(
            finding_id="f2",
            type="conflict",
            summary="Conflict 1",
            status="unverified",
            confidence=1.0,
            evidence=[],
        ),
        Finding(
            finding_id="f3",
            type="conflict",
            summary="Conflict 2",
            status="unverified",
            confidence=1.0,
            evidence=[],
        ),
    ]
    
    conflicts = get_conflicts(findings)
    assert len(conflicts) == 2
    assert all(c.type == "conflict" for c in conflicts)


def test_get_unverified_findings():
    """get_unverified_findings returns all findings with status != verified."""
    findings = [
        Finding(
            finding_id="f1",
            type="info",
            summary="Info 1",
            status="verified",
            confidence=1.0,
            evidence=[],
        ),
        Finding(
            finding_id="f2",
            type="info",
            summary="Info 2",
            status="unverified",
            confidence=0.5,
            evidence=[],
        ),
        Finding(
            finding_id="f3",
            type="conflict",
            summary="Conflict",
            status="needs_human",
            confidence=0.8,
            evidence=[],
        ),
    ]
    
    unverified = get_unverified_findings(findings)
    assert len(unverified) == 2
    assert all(f.status != "verified" for f in unverified)


def test_resolve_bid_tie_by_trust_score():
    """resolve_bid_tie prefers the vendor with higher trust/history score."""
    from conductor.crosscheck import resolve_bid_tie

    c1 = Finding(
        finding_id="r1", type="info", summary="Vendor A rank 1",
        status="verified", confidence=1.0, vendor="Vendor A", rank=1,
    )
    c2 = Finding(
        finding_id="r2", type="info", summary="Vendor B rank 1",
        status="verified", confidence=1.0, vendor="Vendor B", rank=1,
    )
    winner, reason = resolve_bid_tie(
        [c1, c2], trust_scores={"Vendor A": 0.7, "Vendor B": 0.95}
    )
    assert winner.vendor == "Vendor B"
    assert "trust" in reason.lower()


def test_resolve_bid_tie_by_secondary_criteria_and_fallback():
    """resolve_bid_tie uses fewer issues, shorter lead time, then deterministic fallback."""
    from conductor.crosscheck import resolve_bid_tie

    c1 = Finding(
        finding_id="r1", type="info", summary="Vendor A",
        status="verified", confidence=1.0, vendor="Vendor A", rank=1, lead_time_days=45,
    )
    c2 = Finding(
        finding_id="r2", type="info", summary="Vendor B",
        status="verified", confidence=1.0, vendor="Vendor B", rank=1, lead_time_days=30,
    )
    winner, reason = resolve_bid_tie([c1, c2])
    assert winner.vendor == "Vendor B"
    assert "lead time" in reason.lower()

    # Completely identical -> deterministic fallback
    c3 = Finding(
        finding_id="r3", type="info", summary="Vendor C",
        status="verified", confidence=1.0, vendor="Vendor C", rank=1, lead_time_days=30,
    )
    winner2, reason2 = resolve_bid_tie([c2, c3])
    assert winner2.vendor == "Vendor C"
    assert "fallback" in reason2.lower()
