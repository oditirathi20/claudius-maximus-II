"""Evidence verifier — the most important file in the repo.

A finding's quote must exist (after normalization) on the cited page,
otherwise the finding is dropped or marked `unverified`, never shown as
fact. See docs/shared_infrastructure.md §3.
"""
from __future__ import annotations

from typing import Optional

import fitz  # noqa: F401 (PyMuPDF import; broken install fails at import time)

from .schemas import Evidence, VerifyResult


_WS_RE = __import__("re").compile(r"\s+")
_HYPHEN_RE = __import__("re").compile(r"(\w)-\n([a-z])")
_QUOTE_MAP = {
    "\u2018": "'",  # '
    "\u2019": "'",  # '
    "\u201a": "'",
    "\u201b": "'",
    "\u201c": '"',  # "
    "\u201d": '"',  # "
    "\u201e": '"',
    "\u2013": "-",  # en dash
    "\u2014": "-",  # em dash
    "\u00a0": " ",  # nbsp
}


def normalize(text: str) -> str:
    """Normalize case, whitespace, line-break hyphenation, unicode quotes/dashes.

    Canonicalization:
      - re-join words hyphen-split at line breaks ("hy-\\nphen" -> "hyphen")
      - smart quotes/dashes -> ASCII
      - collapse all whitespace runs to single spaces
    """
    text = _HYPHEN_RE.sub(r"\1\2", text)
    for k, v in _QUOTE_MAP.items():
        text = text.replace(k, v)
    return _WS_RE.sub(" ", text).strip().lower()


def verify(evidence: Evidence, store) -> VerifyResult:
    """Check that evidence.quote occurs on evidence.page of evidence.doc_id.

    - normalized quote is a substring of the cited page -> verified, span set
    - fuzzy tolerance only when documented (e.g. OCR noise) -> fuzzy=True
    - anything else (wrong page, paraphrase, empty, other doc) -> verified=False
    """
    # Fetch the page text
    raw = store.get_page(evidence.doc_id, evidence.page)
    if raw is None:
        return VerifyResult(verified=False, reason="page_not_found")

    # Normalize both quote and page text identically
    norm_quote = normalize(evidence.quote)
    norm_page = normalize(raw)

    # Empty quote is a fail
    if not norm_quote:
        return VerifyResult(verified=False, reason="empty_quote")

    # Check if normalized quote is a substring of the normalized page
    if norm_quote in norm_page:
        start = norm_page.find(norm_quote)
        return VerifyResult(
            verified=True,
            fuzzy=False,
            span=(start, start + len(norm_quote)),
            reason="normalized_quote_in_page",
        )

    # Quote not found on page
    return VerifyResult(verified=False, reason="quote_not_on_cited_page")
