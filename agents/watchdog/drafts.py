"""Email drafting grounded in records: PO number, item, promised date,
last communication, what is needed (confirmed date, document, tracking).
The draft shows which records it used. Professional and short.
Never invent facts (dates, quantities, names not in the records).
See docs/delay_watchdog.md §8.
"""
from __future__ import annotations


def draft(job_id: str, finding_id: str) -> dict:
    """Returns {"subject", "body", "records_used": [...]}."""
    raise NotImplementedError
