"""Evidence construction rules shared by mapping and red-flag code.

Two kinds of evidence are allowed:
  * verbatim: a real quote that common.verify checks against the cited page;
  * silent_search: an explicit 'searched pages X-Y, no mention' record.

An assumption is a label, never evidence and never a quote.
"""
from __future__ import annotations

from common.schemas import Evidence
from common.verify import verify

from agents.bid_leveler.models import RowEvidence


def verbatim_evidence(doc_id: str, page: int, quote: str, store) -> RowEvidence:
    """Build a verbatim RowEvidence and let common.verify set `verified`."""
    cleaned = (quote or "").strip()
    if not cleaned:
        raise ValueError("verbatim evidence requires a non-empty quote")
    if page < 1:
        raise ValueError("verbatim evidence requires a 1-based page")
    check = verify(
        Evidence(doc_id=doc_id, page=page, quote=cleaned),
        store,
    )
    return RowEvidence(
        doc_id=doc_id,
        page=page,
        quote=cleaned,
        verified=check.verified,
        kind="verbatim",
        rationale=None if check.verified else (check.reason or "quote did not verify"),
    )


def silent_evidence(
    doc_id: str,
    pages_searched: list[int] | tuple[int, int],
    rationale: str | None = None,
) -> RowEvidence:
    """Explicitly record that a range of pages was searched with no mention."""
    if len(pages_searched) != 2:
        raise ValueError("pages_searched must be [start, end]")
    start, end = int(pages_searched[0]), int(pages_searched[1])
    if start < 1 or end < start:
        raise ValueError("pages_searched must be a valid 1-based range")
    text = (rationale or f"searched pages {start}-{end}, no mention").strip()
    if not text:
        raise ValueError("silent evidence requires a rationale")
    return RowEvidence(
        doc_id=doc_id,
        page=start,
        quote="",
        verified=False,
        kind="silent_search",
        pages_searched=[start, end],
        rationale=text,
    )


def assume_label(text: str) -> str:
    """Format an assumption for display. Never call this an evidence quote."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("assumption label requires text")
    return f"Assumption: {cleaned}"


def has_verified_quote(row: RowEvidence) -> bool:
    return row.kind == "verbatim" and row.verified and bool(row.quote)


def is_silent(row: RowEvidence) -> bool:
    return row.kind == "silent_search"
