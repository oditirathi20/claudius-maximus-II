"""Evidence verifier — the most important file in the repo.

A finding's quote must exist (after normalization) on the cited page,
otherwise the finding is dropped or marked `unverified`, never shown as
fact. See docs/shared_infrastructure.md §3.

Tests (write first): tests/test_verify.py — exact match, line-break
hyphenation, smart quotes, wrong page, paraphrase (must fail), empty
quote (must fail), quote from a different document (must fail).
"""
from __future__ import annotations

from .schemas import Evidence, VerifyResult


def normalize(text: str) -> str:
    """Normalize case, whitespace, line-break hyphenation, unicode quotes/dashes.

    TODO(verify): quote and page text must normalize identically.
    """
    raise NotImplementedError


def verify(evidence: Evidence, store) -> VerifyResult:
    """Check that evidence.quote occurs on evidence.page of evidence.doc_id.

    - normalized quote is a substring of the cited page -> verified, span set
    - fuzzy tolerance only when documented (e.g. OCR noise) -> fuzzy=True
    - anything else (wrong page, paraphrase, empty, other doc) -> verified=False
    """
    raise NotImplementedError
