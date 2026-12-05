"""Drafts tests: grounded email drafting.

Tests that drafts.py correctly drafts grounded emails.
"""
from __future__ import annotations

import pytest

from conductor.drafts import Draft, Drafts


def test_draft_init():
    """test_draft_init initializes draft."""
    draft = Draft(
        to="vendor@company.com",
        subject="Test Subject",
        body="Test body",
        evidence=[],
    )
    assert draft.to == "vendor@company.com"
    assert draft.subject == "Test Subject"


def test_draft_to_dict():
    """test_draft_to_dict converts draft to dictionary."""
    draft = Draft(
        to="vendor@company.com",
        subject="Test Subject",
        body="Test body",
        evidence=[],
    )
    d = draft.to_dict()
    assert d["to"] == "vendor@company.com"
    assert d["subject"] == "Test Subject"
    assert d["body"] == "Test body"


def test_draft_from_dict():
    """test_draft_from_dict creates draft from dictionary."""
    d = {
        "to": "vendor@company.com",
        "subject": "Test Subject",
        "body": "Test body",
        "evidence": [],
    }
    draft = Draft.from_dict(d)
    assert draft.to == "vendor@company.com"
    assert draft.subject == "Test Subject"


def test_drafts_status_request():
    """test_drafts_status_request drafts status request email."""
    drafts = Drafts("data/project_alpha/po_schedule")
    draft = drafts.status_request("PO-1001", "PO-1001-award")
    assert draft.to == "vendor@company.com"
    assert "PO-1001-award" in draft.subject


def test_drafts_reminder():
    """test_drafts_reminder drafts reminder email."""
    drafts = Drafts("data/project_alpha/po_schedule")
    draft = drafts.reminder("PO-1001", "PO-1001-award", 3)
    assert draft.to == "vendor@company.com"
    assert "Reminder" in draft.subject


def test_drafts_escalation():
    """test_drafts_escalation drafts escalation email."""
    drafts = Drafts("data/project_alpha/po_schedule")
    draft = drafts.escalation("PO-1001", "PO-1001-award", "pm@company.com")
    assert draft.to == "pm@company.com"
    assert "Escalation" in draft.subject


def test_drafts_approval_request():
    """test_drafts_approval_request drafts approval request email."""
    drafts = Drafts("data/project_alpha/po_schedule")
    draft = drafts.approval_request("PO-1001", "expediting", "vendor is late")
    assert draft.to == "approver@company.com"
    assert "Approval Request" in draft.subject


def test_drafts_order_change():
    """test_drafts_order_change drafts order change email."""
    drafts = Drafts("data/project_alpha/po_schedule")
    draft = drafts.order_change("PO-1001", "2027-02-15", "2027-03-20")
    assert draft.to == "approver@company.com"
    assert "Order Change Request" in draft.subject


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
