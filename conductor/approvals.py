"""Approval queue and policy.

Automatic: read/analyze documents, routine vendor status emails (mock
outbox, logged), PM escalations.
Requires approval: award recommendation, anything with cost/commitment/
schedule change, anything tagged irreversible.
An approval request shows: what, why, evidence side by side, options,
confidence, and the default if the human does nothing (nothing happens).
See docs/conductor.md §8.
"""
from __future__ import annotations


def requires_approval(action_kind: str, payload: dict) -> bool:
    """Policy check before any side effect."""
    raise NotImplementedError


def request(job_id: str, kind: str, payload: dict) -> str:
    """Create a pending approval; returns approval_id."""
    raise NotImplementedError
