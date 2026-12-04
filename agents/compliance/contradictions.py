"""Internal contradictions in a submittal: the same attribute stated
differently in two places (e.g. summary vs detail page). Each contradiction
is a Finding with evidence from both locations. Only numeric attributes are
compared. See docs/compliance_checker.md §4 (step 7).
"""
from __future__ import annotations

import math
import re

from pydantic import BaseModel

from common.confidence import combine
from common.schemas import Evidence, Finding
from common.verify import normalize, verify

from .deps import Deps
from .unit_rules import parse_unit, states_number


class Statement(BaseModel):
    attribute: str
    item: str = ""
    value: float
    unit: str
    quote: str
    page: int


class Statements(BaseModel):
    statements: list[Statement]


PROMPT = """List every numeric rating or term the supplier states in the pages below, once for EVERY place it is stated, including repeats in summaries and detail tables.
- attribute: a short canonical name; use exactly the same name whenever two lines describe the same property.
- item: the model or component it belongs to, if several are covered; otherwise empty.
- value and unit exactly as written; quote: the exact line; page: its number.

{pages}"""


def _key(text: str) -> str:
    return " ".join(sorted(re.findall(r"[a-z0-9]+", normalize(text))))


def scan(deps: Deps, submittal_doc_id: str) -> list[Finding]:
    found: list[Statement] = []
    # All chunks are collected first so conflicts across chunks are seen.
    for block in deps.page_blocks(submittal_doc_id):
        found += deps.ask(PROMPT.format(pages=block), Statements).statements

    groups: dict[tuple[str, str, str], list[tuple[float, Statement]]] = {}
    for s in found:
        unit = parse_unit(s.unit)
        evidence = Evidence(doc_id=submittal_doc_id, page=s.page, quote=s.quote)
        if unit is None or not states_number(s.quote, s.value) or not verify(evidence, deps.store).verified:
            continue
        groups.setdefault((_key(s.attribute), _key(s.item), unit[0]), []).append((s.value * unit[1], s))

    findings: list[Finding] = []
    for entries in groups.values():
        first_value, first = entries[0]
        other = next((s for v, s in entries[1:] if not math.isclose(v, first_value, rel_tol=1e-6)), None)
        if other is None:
            continue
        confidence, status = combine(0.85, verified=True)
        findings.append(
            Finding(
                finding_id=f"cc-c{len(findings) + 1:03d}",
                type="conflict",
                summary=f"{submittal_doc_id} states {first.attribute} as {first.value:g} {first.unit} (page {first.page}) and {other.value:g} {other.unit} (page {other.page})",
                status=status,
                confidence=confidence,
                evidence=[
                    Evidence(doc_id=submittal_doc_id, page=s.page, quote=s.quote, verified=True)
                    for s in (first, other)
                ],
                recommended_action="Ask the supplier which value is correct",
            )
        )
    return findings
