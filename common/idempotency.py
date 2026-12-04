"""Deterministic idempotency keys + ledger checks.

key = sha256(job_id | action_type | target | purpose | window)
All side effects (queue email, record approval, produce recommendation) go
through `Ledger.try_acquire`. See docs/shared_infrastructure.md §8.
"""
from __future__ import annotations

import hashlib
from typing import Callable


def make_key(
    job_id: str, action_type: str, target: str, purpose: str, window: str = ""
) -> str:
    """Deterministic idempotency key (sha256 hex).

    Identical inputs -> identical key (across processes); any changed input
    -> different key. Construction per §8:
    sha256(job_id | action_type | target | purpose | window).
    """
    payload = "|".join([job_id, action_type, target, purpose, window])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class Ledger:
    """try_acquire returns False if the key was already acquired."""

    def __init__(self, store) -> None:
        self._store = store

    def try_acquire(
        self,
        key: str,
        action: str = "",
        result_ref: str = "",
        effect_fn: Callable | None = None,
    ) -> bool:
        """Acquire `key` exactly once.

        Backed by the store's ledger table: returns True exactly once per
        key, False for all later calls. If `effect_fn(conn)` is given, the
        side-effect row is written in the SAME transaction as the ledger row
        (both commit or both roll back); side effects must never be
        performed outside this guard.
        """
        return self._store.apply_effect(
            key, action, result_ref, effect_fn if effect_fn is not None else (lambda conn: None)
        )

    def has(self, key: str) -> bool:
        return self._store.ledger_has(key)
