"""MOCK outbox: queued messages only. No real email is ever sent.

Table: msg_id, job_id, to, subject, body, status (queued|sent|
awaiting_approval|rejected), idempotency_key, source_finding.
See docs/delay_watchdog.md §10.
"""
from __future__ import annotations


def queue(job_id: str, to: str, subject: str, body: str, idempotency_key: str, source_finding: str | None = None) -> str:
    """Queue a message (idempotent); returns msg id."""
    raise NotImplementedError


def list_messages(job_id: str) -> list[dict]:
    raise NotImplementedError
