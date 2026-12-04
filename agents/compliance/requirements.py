"""Spec -> atomic, checkable requirements.

Tag each with type (numeric/standard/certification/feature/testing/
documentation), unit, tolerance, and mandatory vs preferred (shall/must vs
should/may). See docs/compliance_checker.md §4 (step 2).
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

from common.schemas import Evidence
from common.verify import normalize, verify

from .deps import Deps
from .unit_rules import states_number

ReqType = Literal["numeric", "standard", "certification", "feature", "testing", "documentation"]


class RawRequirement(BaseModel):
    text: str
    type: ReqType
    operator: Literal["min", "max", "equal", "range", "present"] = "present"
    value: float | None = None
    value_max: float | None = None
    unit: str | None = None
    tolerance: float = 0.0
    mandatory: bool = True
    quote: str
    page: int


class RawRequirements(BaseModel):
    requirements: list[RawRequirement]


PROMPT = """Extract every requirement a supplier's equipment or submittal must meet from the specification pages below.{section}
Rules:
- One atomic requirement per item; split sentences that demand several things.
- type "numeric" when there is a number to compare. Give operator (min, max, equal, range), value and unit exactly as written (do not convert units), value_max for ranges, tolerance only if stated.
- Otherwise operator is "present".
- mandatory is false for preferences (should, may).
- Do not skip any sentence containing shall, must or should.
- quote: the exact sentence or line from one page that states the requirement; page: its page number.

{pages}"""


def is_mandatory(quote: str, model_says: bool) -> bool:
    text = normalize(quote)
    if re.search(r"\b(shall|must)\b", text):
        return True
    if re.search(r"\b(should|may|preferred)\b", text):
        return False
    return model_says


def uncovered(deps: Deps, spec_doc_id: str, accepted: list[dict]) -> list[Evidence]:
    """Sentences with shall/must/should that no accepted requirement quotes."""
    quoted = [(r["spec_evidence"]["page"], normalize(r["spec_evidence"]["quote"])) for r in accepted]
    left = []
    for page in range(1, deps.store.page_count(spec_doc_id) + 1):
        for sentence in re.split(r"(?<=\.)\s+", deps.store.get_page_normalized(spec_doc_id, page)):
            if not re.search(r"\b(shall|must|should)\b", sentence):
                continue
            if any(p == page and (q in sentence or sentence in q) for p, q in quoted):
                continue
            probe = Evidence(doc_id=spec_doc_id, page=page, quote=sentence)
            span = verify(probe, deps.store).span
            if span:
                raw = deps.store.get_page(spec_doc_id, page)[span[0] : span[1]]
                left.append(probe.model_copy(update={"quote": raw, "verified": True}))
    return left


def extract(deps: Deps, spec_doc_id: str, section: str | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """Return (requirements, rejected, uncovered_clauses).

    Rejected ones had a quote not on the page. Uncovered clauses state an
    obligation that no requirement captured, even after asking again.
    """
    accepted: list[dict] = []
    rejected: list[dict] = []
    scope = f" Only consider section {section}." if section else ""
    seen: set[tuple[str, str]] = set()

    def collect(block: str) -> None:
        for raw in deps.ask(PROMPT.format(section=scope, pages=block), RawRequirements).requirements:
            key = (normalize(raw.text), normalize(raw.quote))
            if key in seen:
                continue
            seen.add(key)
            evidence = Evidence(doc_id=spec_doc_id, page=raw.page, quote=raw.quote)
            check = verify(evidence, deps.store)
            if not check.verified:
                rejected.append({"text": raw.text, "page": raw.page, "quote": raw.quote, "reason": check.reason})
                continue
            item = raw.model_dump(exclude={"quote", "page"})
            numeric = raw.operator != "present"
            # A number the quote does not contain cannot be used to judge anyone.
            item["value_grounded"] = not numeric or (
                raw.value is not None
                and states_number(raw.quote, raw.value)
                and (raw.value_max is None or states_number(raw.quote, raw.value_max))
                and (not raw.tolerance or states_number(raw.quote, raw.tolerance))
            )
            item["mandatory"] = is_mandatory(raw.quote, raw.mandatory)
            if re.search(r"\b(certificat\w*|listed|listing)\b", normalize(raw.quote)):
                item["type"] = "certification"
            item["req_id"] = f"q-{len(accepted) + 1:03d}"
            item["spec_evidence"] = evidence.model_copy(update={"verified": True}).model_dump()
            accepted.append(item)

    for block in deps.page_blocks(spec_doc_id):
        collect(block)
    # A named section legitimately leaves other clauses out, so only check whole documents.
    if section:
        return accepted, rejected, []
    missed = uncovered(deps, spec_doc_id, accepted)
    if missed:
        collect("\n".join(f"=== PAGE {c.page} ===\n{c.quote}" for c in missed))
        missed = uncovered(deps, spec_doc_id, accepted)
    return accepted, rejected, [c.model_dump() for c in missed]
