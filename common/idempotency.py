"""Deterministic idempotency keys + ledger checks.

key = sha256(job_id | action_type | target | purpose | window)
All side effects (queue email, record approval, produce recommendation) go
through `Ledger.try_acquire`. See docs/shared_infrastructure.md §8.
"""
from __future__ import annotations


def make_key(job_id: str, action_type: str, target: str, purpose: str, window: str = "") -> str:
    """Deterministic idempotency key (sha256 hex)."""
    raise NotImplementedError


class Ledger:
    """try_acquire returns False if the key was already acquired."""

    def __init__(self, store) -> None:
        raise NotImplementedError

    def try_acquire(self, key: str, action: str = "", result_ref: str = "") -> bool:
        raise NotImplementedError

    def has(self, key: str) -> bool:
        raise NotImplementedError
