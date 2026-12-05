"""Extract project-specific checklist rows from spec documents.

The spec is read through ``common.docstore`` and the model is asked once per
page window for *atomic* requirements. The prompt contains only the page text
and the extraction schema: never a bid, an answer key, or an expected row.

Every quote is then checked with ``common.verify.verify``. Quotes that do not
appear on the cited page are retried once for the same window; anything still
unverified is dropped and counted, never returned as a fact.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from pydantic import Field

from common.llm import complete_json
from common.schemas import Evidence
from common.verify import verify

from agents.bid_leveler.models import BidModel, ChecklistRow, RowEvidence

# Categories required by PROJECT.md section 6.2 / docs/bid_leveler.md.
SPEC_CATEGORIES = (
    "ratings",
    "standards",
    "certifications",
    "accessories",
    "testing",
    "documentation",
    "spare_parts",
    "warranty",
    "delivery",
    "payment",
    "validity",
    "escalation",
    "other",
)

_CATEGORY_ALIASES = {
    "rating": "ratings",
    "ratings": "ratings",
    "standard": "standards",
    "standards": "standards",
    "certification": "certifications",
    "certifications": "certifications",
    "approval": "certifications",
    "approvals": "certifications",
    "accessory": "accessories",
    "accessories": "accessories",
    "option": "accessories",
    "options": "accessories",
    "test": "testing",
    "tests": "testing",
    "testing": "testing",
    "documentation": "documentation",
    "documents": "documentation",
    "spare": "spare_parts",
    "spares": "spare_parts",
    "spare part": "spare_parts",
    "spare parts": "spare_parts",
    "spare_parts": "spare_parts",
    "warranty": "warranty",
    "delivery": "delivery",
    "freight": "delivery",
    "payment": "payment",
    "validity": "validity",
    "escalation": "escalation",
}


class AtomicRequirement(BidModel):
    """One explicitly stated requirement returned by the model."""

    label: str
    category: str
    quote: str
    page: int = Field(ge=1)
    required: bool = True


class SpecExtraction(BidModel):
    requirements: list[AtomicRequirement] = Field(default_factory=list)


class SpecRow(BidModel):
    """A verified spec requirement ready for dedupe and id assignment."""

    doc_id: str
    label: str
    category: str
    quote: str
    page: int
    required: bool = True
    verified: bool = True


class SpecExtractResult(BidModel):
    rows: list[SpecRow] = Field(default_factory=list)
    dropped_unverified: int = 0
    pages_seen: int = 0
    empty_pages: list[int] = Field(default_factory=list)
    windows: int = 0


class SpecSource(BidModel):
    """Where a merged requirement was seen (all citations are verified)."""

    doc_id: str
    page: int
    quote: str


class MergedSpecRow(BidModel):
    """One deduplicated spec requirement with every verified source."""

    label: str
    category: str
    quote: str
    doc_id: str
    page: int
    required: bool = True
    source_pages: list[SpecSource] = Field(default_factory=list)


class MergeResult(BidModel):
    spec_rows: list[MergedSpecRow] = Field(default_factory=list)
    baseline_rows: list[ChecklistRow] = Field(default_factory=list)
    dropped_unverified: int = 0
    duplicates_merged: int = 0
    baseline_collisions: int = 0


def canonical_category(raw: str) -> str:
    """Map a model's category wording onto the fixed category set."""
    key = (raw or "").strip().lower().replace("-", "_")
    return _CATEGORY_ALIASES.get(key, "other")


def extract_relevant_quote(text: str, max_len: int = 100) -> str | None:
    """Return a short trimmed quote, or None if empty/too long.

    Kept for callers that only need a snippet; the mapper never trusts this as
    evidence without ``common.verify``.
    """
    if not text or len(text) > max_len:
        return None
    cleaned = text.strip()
    return cleaned or None


def _window_prompt(doc_id: str, pages: list[int], texts: dict[int, str]) -> str:
    blocks = [
        "Extract atomic requirements from this specification excerpt.",
        "Return only requirements that are explicitly stated in the text below.",
        "Do not invent, infer or copy wording from any other document.",
        "For each requirement give a short label, one category, the exact quote,",
        "the page number the quote appears on, and whether it is required.",
        f"Use one of these categories: {', '.join(SPEC_CATEGORIES)}.",
        "",
        f"Document: {doc_id}",
    ]
    for page in pages:
        blocks.extend(["", f"[page {page}]", texts[page]])
    return "\n".join(blocks)


def _verify_candidates(
    candidates: list[AtomicRequirement],
    *,
    store: Any,
    doc_id: str,
    pages: set[int],
) -> tuple[list[SpecRow], int]:
    kept: list[SpecRow] = []
    dropped = 0
    seen: set[tuple[int, str]] = set()
    for item in candidates:
        label = (item.label or "").strip()
        quote = (item.quote or "").strip()
        if not label or not quote or item.page not in pages:
            dropped += 1
            continue
        key = (item.page, quote)
        if key in seen:
            continue
        check = verify(Evidence(doc_id=doc_id, page=item.page, quote=quote), store)
        if not check.verified:
            dropped += 1
            continue
        seen.add(key)
        kept.append(
            SpecRow(
                doc_id=doc_id,
                label=label,
                category=canonical_category(item.category),
                quote=quote,
                page=item.page,
                required=item.required,
                verified=True,
            )
        )
    return kept, dropped


def _extract_window(
    *,
    store: Any,
    doc_id: str,
    pages: list[int],
    job_id: str,
    tracker: Any,
) -> tuple[list[SpecRow], int]:
    texts = {page: store.get_page(doc_id, page) for page in pages}
    prompt = _window_prompt(doc_id, pages, texts)
    kwargs = {
        "system": (
            "You extract atomic requirements from an equipment specification. "
            "Only quote text that is present verbatim on the stated page."
        ),
        "agent": "bid_leveler.spec_extract",
        "job_id": job_id,
        "tracker": tracker,
    }
    first = complete_json(prompt, SpecExtraction, **kwargs)
    kept, dropped = _verify_candidates(
        first.requirements, store=store, doc_id=doc_id, pages=set(pages)
    )

    # One retry for the whole window: a bad quote must never be accepted, and a
    # single re-ask lets the model fix a page number or transcription slip.
    if dropped:
        second = complete_json(prompt, SpecExtraction, **kwargs)
        retried, still_bad = _verify_candidates(
            second.requirements, store=store, doc_id=doc_id, pages=set(pages)
        )
        existing = {(row.page, row.quote) for row in kept}
        for row in retried:
            if (row.page, row.quote) not in existing:
                kept.append(row)
                existing.add((row.page, row.quote))
        # Count only rows the retry also failed to support. If the retry fixed
        # everything, nothing is lost even though the first pass had failures.
        dropped = still_bad if retried else dropped
    return kept, dropped


def extract_spec_rows(
    store: Any,
    doc_ids: str | Sequence[str],
    *,
    job_id: str = "",
    window_pages: int = 2,
    tracker: Any = None,
) -> SpecExtractResult:
    """Extract verified atomic requirements from one or more spec documents.

    A model call is made once per non-empty page window, with one retry when a
    returned quote fails verification. Empty/scanned pages are listed in
    ``empty_pages`` and never treated as 'not required'.
    """
    if window_pages < 1:
        raise ValueError("window_pages must be >= 1")
    ids = [doc_ids] if isinstance(doc_ids, str) else list(doc_ids)
    if not ids:
        raise ValueError("at least one spec doc_id is required")

    rows: list[SpecRow] = []
    dropped = 0
    pages_seen = 0
    empty_pages: list[int] = []
    windows = 0

    for doc_id in ids:
        count = store.page_count(doc_id)
        for start in range(1, count + 1, window_pages):
            end = min(start + window_pages - 1, count)
            pages = list(range(start, end + 1))
            pages_seen += len(pages)
            texts = {page: store.get_page(doc_id, page) for page in pages}
            if not any((text or "").strip() for text in texts.values()):
                empty_pages.extend(pages)
                continue
            windows += 1
            kept, lost = _extract_window(
                store=store,
                doc_id=doc_id,
                pages=pages,
                job_id=job_id,
                tracker=tracker,
            )
            rows.extend(kept)
            dropped += lost

    return SpecExtractResult(
        rows=rows,
        dropped_unverified=dropped,
        pages_seen=pages_seen,
        empty_pages=sorted(empty_pages),
        windows=windows,
    )


def _norm_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _tokens_subset(short: str, long: str) -> bool:
    short_tokens, long_tokens = set(short.split()), set(long.split())
    return bool(short_tokens) and bool(long_tokens) and (
        short_tokens <= long_tokens or long_tokens <= short_tokens
    )


def _category_compatible(spec_category: str, baseline_type: str | None) -> bool:
    if spec_category == "other" or not baseline_type:
        return True
    return baseline_type == spec_category


def _find_baseline(row: SpecRow, baseline_rows: Sequence[ChecklistRow]) -> int | None:
    spec_key = _norm_text(row.label)
    for index, base in enumerate(baseline_rows):
        if not _category_compatible(row.category, base.requirement_type):
            continue
        keys = [_norm_text(base.label), *(_norm_text(alias) for alias in base.aliases)]
        for key in keys:
            if key and (key == spec_key or _tokens_subset(key, spec_key)):
                return index
    return None


def _same_source(existing: Sequence[SpecSource], source: SpecSource) -> bool:
    return any(
        item.doc_id == source.doc_id and item.page == source.page and item.quote == source.quote
        for item in existing
    )


def merge_spec_rows(
    extraction: SpecExtractResult | Sequence[SpecRow],
    baseline_rows: Sequence[ChecklistRow] = (),
) -> MergeResult:
    """Deduplicate verified spec rows and fold baseline duplicates into baseline.

    Requirements repeated across pages/documents are merged by normalized
    label + category. The first verified quote is kept and every source page is
    retained. A spec row that matches a baseline label (or alias) in the same
    category is not added as a new row; the matching baseline row gains a
    verified spec citation instead. Unverified counts from extraction are
    carried through rather than silently discarded.
    """
    if isinstance(extraction, SpecExtractResult):
        rows = list(extraction.rows)
        dropped = extraction.dropped_unverified
    else:
        rows = list(extraction)
        dropped = 0

    baseline = [row.model_copy(deep=True) for row in baseline_rows]
    merged: dict[tuple[str, str], MergedSpecRow] = {}
    duplicates = 0
    collisions = 0

    for row in rows:
        source = SpecSource(doc_id=row.doc_id, page=row.page, quote=row.quote)
        base_index = _find_baseline(row, baseline)
        if base_index is not None:
            collisions += 1
            base = baseline[base_index]
            if not any(
                item.doc_id == source.doc_id
                and item.page == source.page
                and item.quote == source.quote
                for item in base.evidence
            ):
                base.evidence.append(
                    RowEvidence(
                        doc_id=source.doc_id,
                        page=source.page,
                        quote=source.quote,
                        verified=True,
                        kind="verbatim",
                        rationale="spec source",
                    )
                )
            continue

        key = (_norm_text(row.label), row.category)
        if key in merged:
            duplicates += 1
            if not _same_source(merged[key].source_pages, source):
                merged[key].source_pages.append(source)
            continue
        merged[key] = MergedSpecRow(
            label=row.label,
            category=row.category,
            quote=row.quote,
            doc_id=row.doc_id,
            page=row.page,
            required=row.required,
            source_pages=[source],
        )

    return MergeResult(
        spec_rows=list(merged.values()),
        baseline_rows=baseline,
        dropped_unverified=dropped,
        duplicates_merged=duplicates,
        baseline_collisions=collisions,
    )


if __name__ == "__main__":  # pragma: no cover - manual helper
    print("spec_extract.py - extract atomic spec requirements")
    print("Usage: python -m agents.bid_leveler.spec_extract <spec_path>")
