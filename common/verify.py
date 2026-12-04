"""Evidence verifier — the most important file in the repo.

A finding's quote must exist (after normalization) on the cited page,
otherwise the finding is dropped or marked `unverified`, never shown as
fact. See docs/shared_infrastructure.md §3.

Matching is exact after normalization (case, whitespace, line-break
hyphenation, unicode quotes/dashes/ligatures). No fuzzy matching is done,
so `VerifyResult.fuzzy` is always False. A match must also start and end on
a token boundary, so "500 kW" is not accepted on a page saying "1500 kW".

Tests: tests/test_verify.py.
"""
from __future__ import annotations

import unicodedata

from .schemas import Evidence, Finding, VerifyResult

MIN_QUOTE_CHARS = 3

_TRANSLATE = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"', "″": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-",
    "―": "-", "−": "-",
}
_DROP = {"­", "​", "‌", "‍", "﻿"}
_HYPHENS = {"-", "‐", "‑"}


def _normalize_mapped(text: str, keep_break_hyphen: bool = False) -> tuple[str, list[int]]:
    """Normalize text, returning (normalized, raw index of every output char)."""
    out: list[str] = []
    index: list[int] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in _DROP:
            i += 1
            continue
        # A word broken across lines: letter, hyphen, newline, letter.
        if ch in _HYPHENS and i > 0 and text[i - 1].isalpha():
            j = i + 1
            newline = False
            while j < n and text[j].isspace():
                newline = newline or text[j] in "\r\n"
                j += 1
            if newline and j < n and text[j].isalpha():
                if keep_break_hyphen:
                    out.append("-")
                    index.append(i)
                i = j
                continue
        for c in unicodedata.normalize("NFKC", ch):
            c = _TRANSLATE.get(c, c)
            if c.isspace():
                if out and out[-1] != " ":
                    out.append(" ")
                    index.append(i)
                continue
            for low in c.casefold():
                out.append(low)
                index.append(i)
        i += 1
    if out and out[-1] == " ":
        out.pop()
        index.pop()
    return "".join(out), index


def normalize(text: str) -> str:
    """Normalize case, whitespace, line-break hyphenation, unicode quotes/dashes."""
    return _normalize_mapped(text)[0]


def _on_boundary(page: str, start: int, end: int) -> bool:
    """True if page[start:end] does not cut a word or a number in half."""
    first, last = page[start], page[end - 1]
    if start > 0:
        before = page[start - 1]
        if first.isalnum() and before.isalnum():
            return False
        # "5 kA" inside "2.5 kA" or "1,5 kA"
        if first.isdigit() and before in ".," and start > 1 and page[start - 2].isdigit():
            return False
    if end < len(page):
        after = page[end]
        if last.isalnum() and after.isalnum():
            return False
        if last.isdigit() and after in ".," and end + 1 < len(page) and page[end + 1].isdigit():
            return False
    return True


def _find(page: str, quote: str) -> int:
    pos = page.find(quote)
    while pos != -1:
        if _on_boundary(page, pos, pos + len(quote)):
            return pos
        pos = page.find(quote, pos + 1)
    return -1


def verify(evidence: Evidence, store) -> VerifyResult:
    """Check that evidence.quote occurs on evidence.page of evidence.doc_id.

    `store` needs `get_page(doc_id, page) -> str` raising LookupError for an
    unknown document or page. Does not modify `evidence`.
    """
    quote = normalize(evidence.quote or "")
    if len(quote) < MIN_QUOTE_CHARS:
        return VerifyResult(verified=False, reason="quote is empty or too short")
    try:
        raw = store.get_page(evidence.doc_id, evidence.page)
    except LookupError as exc:
        return VerifyResult(verified=False, reason=f"page not found: {exc}")
    if not raw:
        return VerifyResult(verified=False, reason="cited page has no text")

    # Second pass keeps the hyphen, for compounds split at it ("single-\nphase").
    for keep in (False, True):
        page, index = _normalize_mapped(raw, keep_break_hyphen=keep)
        pos = _find(page, quote)
        if pos != -1:
            span = (index[pos], index[pos + len(quote) - 1] + 1)
            return VerifyResult(verified=True, span=span)
    return VerifyResult(verified=False, reason="quote not found on cited page")


def verify_finding(finding: Finding, store) -> Finding:
    """Return a copy with each evidence flagged.

    If the finding has no evidence, or any quote fails, its status becomes
    `unverified`. A passing finding keeps its status (so `needs_human` stays).
    """
    checked = [
        e.model_copy(update={"verified": verify(e, store).verified}) for e in finding.evidence
    ]
    status = finding.status
    if not checked or not all(e.verified for e in checked):
        status = "unverified"
    return finding.model_copy(update={"evidence": checked, "status": status})
