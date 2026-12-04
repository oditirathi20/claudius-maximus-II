"""Requirement <-> submittal matching, with citations from both documents.

The LLM reads the pages and returns value + quote + page; code then decides
pass/fail. See docs/compliance_checker.md §4 (step 3) and §5.
"""
from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from common.confidence import combine
from common.schemas import Evidence
from common.verify import normalize, verify

from .deps import Deps
from .unit_rules import evaluate, states_number


class RawMatch(BaseModel):
    req_id: str
    found: bool
    submittal_value: float | None = None
    unit: str | None = None
    quote: str | None = None
    page: int | None = None
    power_factor: float | None = None
    power_factor_quote: str | None = None
    power_factor_page: int | None = None
    judgment: Literal["complies", "deviates", "unclear"] = "unclear"
    substitution: bool = False
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    explanation: str = ""


class RawMatches(BaseModel):
    matches: list[RawMatch]


PROMPT = """For each requirement, find what the supplier submittal below states about it. Return one match per req_id.
Rules:
- found is false only if these pages say nothing about the requirement.
- quote: the exact line from one page; page: its number.
- For numeric requirements give submittal_value and unit exactly as written (never convert, never copy the required value unless the submittal states it).
- If kW and kVA differ and the submittal states a power factor, give it with its quote and page.
- substitution is true if a different product, material or standard is offered as an equal or alternative.
- judgment: complies, deviates or unclear. Vague, conditional or promissory wording is unclear.
- confidence: 0 to 1.

REQUIREMENTS:
{requirements}

SUBMITTAL PAGES:
{pages}"""

_SUBSTITUTE = re.compile(r"\b(or equal|as an? equal|or equivalent|equivalent to|substitut\w*|in lieu of|alternative to)\b")
_HEDGE = re.compile(r"\b(pending|not included|not available|upon request|by others|to be (confirmed|determined|submitted)|tbd|in progress|applied for)\b")


def find_matches(deps: Deps, requirements: list[dict], submittal_doc_id: str, use_cache: bool = True) -> dict[str, RawMatch]:
    """Best match per req_id across all page chunks (found beats not found)."""
    brief = [
        {k: r[k] for k in ("req_id", "text", "type", "operator", "value", "value_max", "unit")}
        for r in requirements
    ]
    best: dict[str, RawMatch] = {}
    for block in deps.page_blocks(submittal_doc_id):
        prompt = PROMPT.format(requirements=json.dumps(brief, indent=1), pages=block)
        for m in deps.ask(prompt, RawMatches, use_cache=use_cache).matches:
            old = best.get(m.req_id)
            if old is None or (m.found, m.confidence) > (old.found, old.confidence):
                best[m.req_id] = m
    return best


def _power_factor(deps: Deps, doc_id: str, m: RawMatch) -> tuple[float | None, Evidence | None]:
    """Use a power factor only if the submittal verifiably states it."""
    if m.power_factor is None:
        return None, None
    quote, page = m.power_factor_quote or m.quote, m.power_factor_page or m.page
    if not quote or page is None or not states_number(quote, m.power_factor):
        return None, None
    ev = Evidence(doc_id=doc_id, page=page, quote=quote)
    if not verify(ev, deps.store).verified:
        return None, None
    return m.power_factor, ev.model_copy(update={"verified": True})


def decide(deps: Deps, req: dict, m: RawMatch | None, doc_id: str) -> dict:
    """Turn one model match into a verdict. Code has the last word."""
    pages = deps.store.page_count(doc_id)
    result = {
        "req_id": req["req_id"], "verdict": "unclear", "submittal_value": None, "unit": None,
        "submittal_evidence": None, "extra_evidence": [], "mandatory": req["mandatory"],
        "blocking": False, "confidence": 0.0, "explanation": "", "needs_human": True,
    }

    def finish(verdict: str, why: str, confidence: float, status: str) -> dict:
        if status != "verified" and verdict != "unclear":
            why = f"low confidence ({verdict} suggested): {why}"
            verdict = "unclear"
        result.update(
            verdict=verdict, explanation=why, confidence=confidence,
            needs_human=verdict == "unclear",
            blocking=req["mandatory"] and verdict in ("deviates", "missing"),
        )
        return result

    if m is None:
        return finish("unclear", "the model returned no answer for this requirement", 0.0, "needs_human")

    if not m.found:
        blank = deps.store.empty_pages(doc_id)
        if blank:
            return finish("unclear", f"not found, but pages {blank} have no readable text", 0.0, "needs_human")
        confidence, status = combine(m.confidence, verified=True)
        return finish("missing", f"nothing found in {doc_id}, searched pages 1-{pages}", confidence, status)

    evidence = Evidence(doc_id=doc_id, page=m.page or 0, quote=m.quote or "")
    if not verify(evidence, deps.store).verified:
        confidence, _ = combine(m.confidence, verified=False)
        return finish("unclear", "the model's submittal quote is not on the cited page; discarded", confidence, "unverified")
    result["submittal_evidence"] = evidence.model_copy(update={"verified": True}).model_dump()
    quote = normalize(evidence.quote)

    # A substitute is always a human decision, even when the spec says "or equal".
    if m.substitution or _SUBSTITUTE.search(quote):
        confidence, _ = combine(m.confidence, verified=True)
        return finish("unclear", f"substitution offered; needs engineer approval. {m.explanation}".strip(), confidence, "needs_human")

    if req["operator"] != "present":
        if not req["value_grounded"]:
            return finish("unclear", "the required number could not be confirmed in the spec quote", 0.0, "needs_human")
        if m.submittal_value is None or not states_number(evidence.quote, m.submittal_value):
            return finish("unclear", "no offered number is written in the cited quote", 0.0, "needs_human")
        factor, factor_ev = _power_factor(deps, doc_id, m)
        verdict, why = evaluate(
            req["operator"], req["value"], req["unit"], m.submittal_value, m.unit,
            value_max=req["value_max"], tolerance=req["tolerance"], power_factor=factor,
        )
        # The unit must be what the quote says, not the model's rewrite.
        if m.unit and not re.search(rf"(?<![a-z]){re.escape(normalize(m.unit))}(?![a-z])", quote):
            verdict, why = "unclear", f"unit {m.unit!r} is not written in the cited quote"
        result.update(submittal_value=m.submittal_value, unit=m.unit)
        if factor_ev and factor_ev.quote != evidence.quote:
            result["extra_evidence"] = [factor_ev.model_dump()]
        confidence, status = combine(m.confidence, verified=True, rules_agree=verdict != "unclear")
        return finish(verdict, why, confidence, status)

    verdict, why = m.judgment, m.explanation or f"model judgment: {m.judgment}"
    agrees = None
    if verdict == "complies" and _HEDGE.search(quote):
        verdict, why, agrees = "unclear", "the quoted wording is conditional or incomplete", False
    confidence, status = combine(m.confidence, verified=True, rules_agree=agrees)
    return finish(verdict, why, confidence, status)
