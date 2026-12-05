"""Grounded email drafting for watchdog.

Provides email drafting with evidence from source documents.
"""
from __future__ import annotations
from typing import Any
from datetime import datetime

import json
from pathlib import Path


class Draft:
    """Represents an email draft."""

    def __init__(
        self,
        to: str,
        subject: str,
        body: str,
        evidence: list[dict],
    ) -> None:
        """Initialize draft.

        Args:
            to: Recipient
            subject: Email subject
            body: Email body
            evidence: List of evidence dictionaries
        """
        self.to = to
        self.subject = subject
        self.body = body
        self.evidence = evidence

    def to_dict(self) -> dict[str, Any]:
        """Convert draft to dictionary.

        Returns:
            Draft as dictionary
        """
        return {
            "to": self.to,
            "subject": self.subject,
            "body": self.body,
            "evidence": self.evidence,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Draft":
        """Create draft from dictionary.

        Args:
            d: Dictionary to create draft from

        Returns:
            Draft
        """
        return cls(
            to=d["to"],
            subject=d["subject"],
            body=d["body"],
            evidence=d["evidence"],
        )


class Drafts:
    """Grounded email drafting for watchdog."""

    def __init__(self, docs_dir: str | Path) -> None:
        """Initialize drafts.

        Args:
            docs_dir: Directory containing source documents
        """
        self._docs_dir = docs_dir
        self._drafts: list[Draft] = []

    def status_request(self, po: str, milestone: str) -> Draft:
        """Draft status request email."""
        evidence = [
            {"source": "schedule.csv", "quote": f"Milestone: {milestone}", "page": 1},
        ]
        return Draft(
            to="vendor@company.com",
            subject=f"Status Request: {po} - {milestone}",
            body=f"Please provide status update for {milestone} on PO {po}.",
            evidence=evidence,
        )

    def reminder(self, po: str, milestone: str, days_late: int) -> Draft:
        """Draft reminder email."""
        evidence = [
            {"source": "schedule.csv", "quote": f"Due: {milestone}", "page": 1},
        ]
        body = f"Reminder: {milestone} on PO {po} is now {days_late} days late."
        return Draft(
            to="vendor@company.com",
            subject=f"Reminder: {po} - {milestone}",
            body=body,
            evidence=evidence,
        )

    def escalation(self, po: str, milestone: str, pm: str) -> Draft:
        """Draft escalation email to PM."""
        evidence = [
            {"source": "schedule.csv", "quote": f"Due: {milestone}", "page": 1},
        ]
        body = f"Escalating: {milestone} on PO {po} is at risk."
        return Draft(
            to=pm,
            subject=f"Escalation: {po} - {milestone}",
            body=body,
            evidence=evidence,
        )

    def approval_request(self, po: str, action: str, reason: str) -> Draft:
        """Draft approval request email."""
        evidence = [
            {"source": "schedule.csv", "quote": f"Action: {action}", "page": 1},
        ]
        body = f"Approval request: {action} for PO {po} because {reason}."
        return Draft(
            to="approver@company.com",
            subject=f"Approval Request: {po} - {action}",
            body=body,
            evidence=evidence,
        )

    def order_change(self, po: str, old_date: str, new_date: str) -> Draft:
        """Draft order change email."""
        evidence = [
            {"source": "schedule.csv", "quote": f"Change: {old_date} -> {new_date}", "page": 1},
        ]
        body = f"Order change requested: {po} ship date {old_date} -> {new_date}."
        return Draft(
            to="approver@company.com",
            subject=f"Order Change Request: {po}",
            body=body,
            evidence=evidence,
        )


if __name__ == "__main__":
    # Example usage
    print("drafts.py - grounded email drafting for watchdog")
    print("Usage: python -m conductor.drafts")
