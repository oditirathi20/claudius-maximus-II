"""Deterministic red-flag rules for bid leveling (T116).

Nine rule families, per docs/bid_leveler.md §6:

- ``hidden_exclusion``  scope exclusions buried in clarifications/exceptions
  ("not included", "excluded from", "at additional cost", ...)
- ``deferred_pricing``  "by others", N.I.C., "allowance", "TBD",
  "subject to" — wording that defers scope or price instead of stating it
- ``freight``           FOB / FCA / EXW — freight not included in the price
  (a delivered Incoterm such as DDP is not a flag)
- ``validity``          price validity ends before the expected award date
- ``escalation``        escalation / surcharge clauses
- ``warranty``          warranty shorter than the spec requirement
- ``lead_time``         lead time (plus factory testing) lands after need-by
- ``front_loaded_payment`` payment heavily front-loaded (advance at order)
- ``contradiction``     the same commercial/technical attribute stated
  with different values on different pages (summary / price table /
  detail). Numeric values are compared after unit and thousands-
  separator normalization, text values after case/whitespace
  normalization; a finding carries one quote per side

Every rule is a pure function of ``(store, doc_id, context)``: regexes over
the document text plus calendar arithmetic. No LLM call, no clock access,
no I/O beyond ``store.page_count`` / ``store.get_page``. A rule fires only
on a line it actually located; that line is the quote. ``make_finding``
checks each quote with ``common.verify.verify`` before the Finding exists:
the status is ``verified`` when the quote verifies and ``unverified`` when
it fails. Rules never return bare strings, and a rule with no evidence in
the document returns no Finding.

``run_llm_red_flags`` is the one LLM pass (T117): it reads the
clarifications / exceptions / assumptions / terms pages selected by
``store.search`` and asks for Finding-shaped candidates. The prompt carries
only the selected page text, checklist row labels, and the candidate
schema — never a project name, an answer, or an expected flag. Every
candidate quote is checked with ``common.verify.verify``: a failed quote is
dropped and counted in ``dropped_unverified`` and never reaches the
findings as verified. The pass is opt-in via ``run_red_flags(
use_llm=True, ...)`` (the level_bids pipeline enables it); the
deterministic rules above never call a model.

``store`` needs ``page_count(doc_id)`` and ``get_page(doc_id, page)``
(see ``common.docstore.DocStore``). Context fields are optional: a rule
that needs a field returns nothing when the field is unset — it never
guesses and never consults the clock.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from pydantic import Field

from common import confidence as _confidence
from common import llm as _llm
from common import verify as _verify
from common.schemas import Evidence, Finding, Impact

from agents.bid_leveler import commercial as C
from agents.bid_leveler.models import BidModel

__all__ = [
    "BidContext",
    "RULES",
    "make_finding",
    "run_red_flags",
    "normalize_number",
    "normalize_text",
    "page_role",
    "FindingCandidate",
    "LLMRedFlagCandidates",
    "LLMRedFlagResult",
    "run_llm_red_flags",
    "select_fine_print_pages",
    "rule_hidden_exclusions",
    "rule_deferred_pricing",
    "rule_freight",
    "rule_validity",
    "rule_escalation",
    "rule_warranty",
    "rule_lead_time",
    "rule_front_loaded_payment",
    "rule_contradictions",
    "FAMILY_HIDDEN",
    "FAMILY_DEFERRED",
    "FAMILY_FREIGHT",
    "FAMILY_VALIDITY",
    "FAMILY_ESCALATION",
    "FAMILY_WARRANTY",
    "FAMILY_LEAD_TIME",
    "FAMILY_PAYMENT",
    "FAMILY_CONTRADICTION",
]

FAMILY_HIDDEN = "hidden_exclusion"
FAMILY_DEFERRED = "deferred_pricing"
FAMILY_FREIGHT = "freight"
FAMILY_VALIDITY = "validity"
FAMILY_ESCALATION = "escalation"
FAMILY_WARRANTY = "warranty"
FAMILY_LEAD_TIME = "lead_time"
FAMILY_PAYMENT = "front_loaded_payment"
FAMILY_CONTRADICTION = "contradiction"

# Deterministic-rule confidence: high when the quote verifies (the rule hit
# plus a verified quote is the whole justification); capped below the
# abstention threshold when the quote fails.
_CONF_VERIFIED = 0.9
_CONF_UNVERIFIED = 0.3  # common.confidence.UNVERIFIED_CAP


@dataclass(frozen=True)
class BidContext:
    """Business context for the date-comparison rules.

    All fields optional. ``order_date`` is the date the order is placed /
    the bid submitted — the reference point for validity and lead-time
    arithmetic. ``award_by`` wins over ``award_window_days`` (window is
    measured from ``order_date``). ``test_days`` is factory testing time
    that must fit inside the delivery schedule (added to the lead time).
    """

    need_by: date | None = None
    order_date: date | None = None
    award_by: date | None = None
    award_window_days: int | None = None
    spec_warranty_months: float | None = None
    test_days: int = 0
    front_load_pct: float = 30.0


def _sentence_lines(store, doc_id: str):
    """Yield (page, line, quote): `quote` adds the next line when the sentence
    visibly runs on (no closing punctuation, next line starts in lower case)."""
    lines = list(_lines(store, doc_id))
    for i, (page, line) in enumerate(lines):
        quote = line
        if i and lines[i - 1][0] == page and line[:1].islower() and not lines[i - 1][1].endswith((".", ":", ";")):
            quote = f"{lines[i - 1][1]} {line}"  # the sentence began on the line above
        if i + 1 < len(lines):
            next_page, following = lines[i + 1]
            if next_page == page and not line.endswith((".", ":", ";")) and following[:1].islower():
                quote = f"{quote} {following}"
        yield page, line, quote


def _lines(store, doc_id: str):
    """Yield (page, stripped_line) for every non-empty line, page order."""
    for page in range(1, store.page_count(doc_id) + 1):
        for line in store.get_page(doc_id, page).splitlines():
            line = line.strip()
            if line:
                yield page, line


def make_finding(
    store,
    doc_id: str,
    family: str,
    ftype: str,
    summary: str,
    evidence: list[tuple[int, str]],
    impact: Impact | None = None,
    action: str | None = None,
) -> Finding:
    """Build a Finding from ``(page, quote)`` evidence.

    ``common.verify`` decides ``Evidence.verified`` for each quote; the
    Finding's status is ``verified`` only when every quote verifies,
    otherwise ``unverified``. Raises ValueError on empty evidence — a rule
    without evidence produces no Finding at all.
    """
    if not evidence:
        raise ValueError("a red-flag finding requires evidence")
    evs: list[Evidence] = []
    ok = True
    for page, quote in evidence:
        ev = Evidence(doc_id=doc_id, page=page, quote=quote)
        ev.verified = _verify.verify(ev, store).verified
        ok = ok and ev.verified
        evs.append(ev)
    payload = f"{doc_id}|{family}|" + "||".join(f"{p}:{q}" for p, q in evidence)
    digest = hashlib.sha1(payload.encode()).hexdigest()[:8]
    return Finding(
        finding_id=f"rf-{family}-{digest}",
        type=ftype,
        summary=summary,
        status="verified" if ok else "unverified",
        confidence=_CONF_VERIFIED if ok else _CONF_UNVERIFIED,
        evidence=evs,
        impact=impact,
        specialist="bid_leveler",
        recommended_action=action,
    )


# --------------------------------------------------------------------------
# 1. hidden exclusions (clarifications / exceptions / fine print)
# --------------------------------------------------------------------------

_EXCLUSION_RES = (
    re.compile(r"\bnot included\b", re.I),
    re.compile(r"\bexcluded from\b", re.I),
    re.compile(r"\bexcluded in\b", re.I),
    re.compile(r"\bis excluded\b", re.I),
    re.compile(r"\bshall be excluded\b", re.I),
    re.compile(r"\bat additional cost\b", re.I),
    re.compile(r"\bnot part of\b", re.I),
    re.compile(r"\bnot in the (?:base )?(?:scope|price|offer|total)\b", re.I),
    re.compile(r"\bnot in (?:our|this) (?:scope|offer|price)\b", re.I),
    re.compile(r"\bheld within the (?:total )?price\b", re.I),
    re.compile(r"\bno physical\b", re.I),
    re.compile(r"\bnot covered by\b", re.I),
)


_NOTHING_EXCLUDED = re.compile(r"\b(nothing else|no other|none of)\b[^.]{0,60}\b(exclu\w+|not included)\b", re.I)


def rule_hidden_exclusions(store, doc_id: str, ctx: BidContext) -> list[Finding]:
    """Scope exclusions stated away from the price table.

    One Finding per line that asserts an exclusion; the line is the quote.
    """
    out: list[Finding] = []
    seen: set[tuple[int, str]] = set()
    previous_hit = False
    for page, line, quote in _sentence_lines(store, doc_id):
        if _NOTHING_EXCLUDED.search(quote):
            continue  # "nothing else is excluded" is the opposite of an exclusion
        own = any(rx.search(line) for rx in _EXCLUSION_RES)
        # Also catch a phrase broken across the two lines.
        split = not own and quote != line and any(rx.search(quote) for rx in _EXCLUSION_RES)
        if split and any(rx.search(quote[len(line) :]) for rx in _EXCLUSION_RES):
            split = False  # wholly on the next line; it is reported there
        if (own or split) and (page, quote) not in seen:
            seen.add((page, quote))
            out.append(make_finding(
                store, doc_id, FAMILY_HIDDEN, "exclusion",
                f"Hidden exclusion: {quote}",
                [(page, quote)],
                action="Confirm the excluded item with the vendor and price it as an adder.",
            ))
    return out


_SUBSTITUTE_RE = re.compile(
    r"\bor (approved )?equal\b|\bor equivalent\b|\bequivalent to the specified\b|\bas an? (approved )?equal\b|\bin lieu of\b",
    re.I,
)


def rule_substitution(store, doc_id: str, ctx: BidContext) -> list[Finding]:
    """A substitute offered in place of a specified item needs an engineer."""
    out: list[Finding] = []
    for page, line in _lines(store, doc_id):
        if _SUBSTITUTE_RE.search(line):
            found = make_finding(
                store, doc_id, "substitution", "risk",
                f"Substitution offered, needs engineer approval: {line}",
                [(page, line)],
                action="Engineer to approve or reject the substitute.",
            )
            out.append(found)
    return out


# --------------------------------------------------------------------------
# 2. deferred / incomplete pricing language
# --------------------------------------------------------------------------

_DEFERRED_RES = (
    ("by others", re.compile(r"\bby others\b", re.I), "exclusion"),
    ("N.I.C.", re.compile(r"\bN\.?I\.?C\.?\b|\bno information contained\b", re.I), "risk"),
    ("allowance", re.compile(r"\ballowance\w*", re.I), "exclusion"),
    ("TBD", re.compile(
        r"\bT\.?B\.?D\.?\b|\bTBA\b|\bto be (?:determined|confirmed|agreed|decided)\b",
        re.I), "risk"),
    ("subject to", re.compile(r"\bsubject to\b", re.I), "risk"),
)


def rule_deferred_pricing(store, doc_id: str, ctx: BidContext) -> list[Finding]:
    """'by others' / N.I.C. / allowance / TBD / 'subject to' wording.

    'by others' and 'allowance' are exclusions in price disguise (the item
    is not in the delivered scope); N.I.C./TBD/'subject to' leave price or
    scope undecided. One Finding per line.
    """
    out: list[Finding] = []
    seen: set[tuple[int, str]] = set()
    for page, line in _lines(store, doc_id):
        markers = [name for name, rx, _t in _DEFERRED_RES if rx.search(line)]
        if not markers or (page, line) in seen:
            continue
        seen.add((page, line))
        ftype = (
            "exclusion"
            if any(name in ("by others", "allowance") for name in markers)
            else "risk"
        )
        out.append(make_finding(
            store, doc_id, FAMILY_DEFERRED, ftype,
            f"Incomplete pricing language ({', '.join(markers)}): {line}",
            [(page, line)],
            action="Ask the vendor to state the item and its price in writing.",
        ))
    return out


# --------------------------------------------------------------------------
# 3. freight: FOB (freight excluded) vs delivered
# --------------------------------------------------------------------------

_EXCLUDED_INCOTERMS = {"FOB", "FCA", "EXW"}


def rule_freight(store, doc_id: str, ctx: BidContext) -> list[Finding]:
    """Freight not included in the price (FOB factory & co.).

    A delivered Incoterm (DDP, DAP, ...) is the baseline and not a flag.
    """
    for page, line in _lines(store, doc_id):
        r = C.parse_incoterm(line)
        if r.ok and r.value in _EXCLUDED_INCOTERMS:
            return [make_finding(
                store, doc_id, FAMILY_FREIGHT, "exclusion",
                f"Freight not included in price (Incoterm {r.value}): {line}",
                [(page, line)],
                action="Price freight and insurance to the site as an adder.",
            )]
    return []


# --------------------------------------------------------------------------
# 4. price validity shorter than the award window
# --------------------------------------------------------------------------


def rule_validity(store, doc_id: str, ctx: BidContext) -> list[Finding]:
    """Price validity that ends before the expected award date.

    Needs ``order_date`` (reference) and an award date: ``award_by`` or
    ``order_date + award_window_days``. Without them there is no window to
    compare, so no Finding.
    """
    hit = None
    for page, line in _lines(store, doc_id):
        r = C.parse_validity(line)
        if r.ok:
            hit = (page, line, r.value)
            break
    if hit is None or ctx.order_date is None:
        return []
    page, line, value = hit
    if isinstance(value, date):
        end = value
    else:
        end = C.add_duration(ctx.order_date, value)
    award_by = ctx.award_by
    if award_by is None and ctx.award_window_days is not None:
        award_by = ctx.order_date + timedelta(days=ctx.award_window_days)
    if award_by is None or end >= award_by:
        return []
    return [make_finding(
        store, doc_id, FAMILY_VALIDITY, "risk",
        f"Price validity ends {end.isoformat()}, before expected award "
        f"{award_by.isoformat()}: {line}",
        [(page, line)],
        impact=Impact(schedule_days=(award_by - end).days),
        action="Request price validity covering the award window.",
    )]


# --------------------------------------------------------------------------
# 5. escalation / surcharge
# --------------------------------------------------------------------------

_SURCHARGE_RE = re.compile(r"\bsurcharge\w*", re.I)


def rule_escalation(store, doc_id: str, ctx: BidContext) -> list[Finding]:
    """Escalation or surcharge clauses that let the price increase."""
    for page, line in _lines(store, doc_id):
        r = C.parse_escalation(line)
        if r.ok and r.value > 0:
            return [make_finding(
                store, doc_id, FAMILY_ESCALATION, "risk",
                f"Escalation clause: price may increase by {r.value:g}%. {line}",
                [(page, line)],
                action="Negotiate a fixed price or a cap on the escalation.",
            )]
        if _SURCHARGE_RE.search(line) and "%" in line:
            return [make_finding(
                store, doc_id, FAMILY_ESCALATION, "risk",
                f"Surcharge clause: {line}",
                [(page, line)],
                action="Negotiate the surcharge out of the price.",
            )]
    return []


# --------------------------------------------------------------------------
# 6. warranty shorter than spec
# --------------------------------------------------------------------------


def _months(d) -> float | None:
    if d.unit == "months":
        return float(d.amount)
    if d.unit == "years":
        return float(d.amount) * 12.0
    return None


def _fmt_months(months: float) -> str:
    return str(int(months)) if months == int(months) else f"{months:g}"


def rule_warranty(store, doc_id: str, ctx: BidContext) -> list[Finding]:
    """Warranty shorter than the spec requirement.

    Needs ``spec_warranty_months``. Ambiguous warranty wording (two
    durations) is skipped — no guess, no Finding.
    """
    if ctx.spec_warranty_months is None:
        return []
    for page, line in _lines(store, doc_id):
        r = C.parse_warranty(line)
        if not r.ok:
            continue
        months = _months(r.value)
        if months is None:
            continue
        if months < ctx.spec_warranty_months:
            return [make_finding(
                store, doc_id, FAMILY_WARRANTY, "deviation",
                f"Warranty {_fmt_months(months)} months is shorter than the "
                f"spec requirement of {_fmt_months(ctx.spec_warranty_months)} "
                f"months. {line}",
                [(page, line)],
                action="Request warranty extension to spec (price as an adder).",
            )]
    return []


# --------------------------------------------------------------------------
# 7. lead time later than need-by, including testing
# --------------------------------------------------------------------------


def rule_lead_time(store, doc_id: str, ctx: BidContext) -> list[Finding]:
    """Lead time that lands after need-by, factory testing included.

    Delivery date = ``order_date`` + lead time + ``test_days``. Needs both
    ``order_date`` and ``need_by``; otherwise no Finding.
    """
    if ctx.need_by is None or ctx.order_date is None:
        return []
    for page, line in _lines(store, doc_id):
        r = C.parse_lead_time(line)
        if not r.ok:
            continue
        d = r.value
        if d.unit == "days":
            lead_days = d.amount
        elif d.unit == "weeks":
            lead_days = d.amount * 7
        else:
            continue
        delivery = ctx.order_date + timedelta(
            days=lead_days + (ctx.test_days or 0)
        )
        if delivery > ctx.need_by:
            testing = f", including {ctx.test_days} days factory testing" \
                if ctx.test_days else ""
            return [make_finding(
                store, doc_id, FAMILY_LEAD_TIME, "risk",
                f"Lead time of {lead_days} days lands "
                f"{delivery.isoformat()}, after need-by "
                f"{ctx.need_by.isoformat()}{testing}. {line}",
                [(page, line)],
                impact=Impact(schedule_days=(delivery - ctx.need_by).days),
                action="Request earlier delivery or an expedite plan; "
                       "confirm factory testing fits the schedule.",
            )]
    return []


# --------------------------------------------------------------------------
# 8. front-loaded payment
# --------------------------------------------------------------------------


def rule_front_loaded_payment(store, doc_id: str, ctx: BidContext) -> list[Finding]:
    """Payment terms that put a heavy share at order.

    The advance is the largest milestone due at order ("with/on/upon
    order", "advance on order"); a share at or above ``front_load_pct``
    (default 30%) is flagged.
    """
    for page, line in _lines(store, doc_id):
        r = C.parse_payment(line)
        if not r.ok:
            continue
        advances = [
            t.percent for t in r.value
            if t.event == "order" and t.percent is not None
        ]
        if advances and max(advances) >= ctx.front_load_pct:
            return [make_finding(
                store, doc_id, FAMILY_PAYMENT, "risk",
                f"Front-loaded payment: {max(advances):g}% due at order. {line}",
                [(page, line)],
                action="Negotiate a milestone schedule; front-loaded "
                       "payment is cash risk.",
            )]
    return []


# --------------------------------------------------------------------------
# 9. contradictions across summary / price table / detail pages
# --------------------------------------------------------------------------

# One attribute per spec: a commercial or technical quantity that a bid
# typically restates on its summary page, its price table, and its detail
# pages. The comparison is cross-page: an attribute stated with two or
# more distinct normalized values on two or more distinct pages is a
# contradiction, and the first line stating each value is a Finding quote
# (both sides quoted, each checked with common.verify).
#
# Numeric specs capture a number plus an optional SI prefix and unit; the
# stated value is normalized to the spec's base unit and thousands
# separators are dropped, so "4,000 A", "4000 A" and "4.0 kA" all land on
# 4000 A — a compatible restatement — while "4.8 kA" vs "4000 A" is a
# contradiction. Text specs are compared after case/whitespace
# normalization: "DDP" and " ddp  " are compatible, "DDP" vs "FOB" is a
# contradiction.

_NUM = r"\d{1,6}(?:,\d{3})*(?:\.\d+)?"     # money: leading digits + ,groups
_NUM_S = r"\d{1,3}(?:\.\d+)?"              # durations (days, weeks, months)
_NUM_M = r"\d{1,4}(?:,\d{3})*(?:\.\d+)?"   # ratings (A, kA, V, kW)
_SI = r"(?:k|M|G|m|u)"                     # optional SI prefix


def normalize_number(raw: str, factor: float = 1.0) -> float:
    """Numeric normalization for contradiction comparison.

    Strips thousands separators ("1,252,680" -> 1252680) and applies the
    unit ``factor`` of the attribute spec, so a value stated in another
    unit of the same attribute ("4.8 kA", factor 1000 for an ampere-base
    attribute) lands on the same number as its base-unit restatement.
    """
    return round(float(raw.replace(",", "")) * factor, 6)


def normalize_text(text: str) -> str:
    """Text normalization for contradiction comparison: case and whitespace.

    "DDP", " ddp ", and "Ddp" all normalize to "ddp".
    """
    return " ".join(text.casefold().split())


class _AttrSpec:
    """One repeated commercial/technical attribute (see the section note).

    ``kind`` "num": regex groups are number, optional SI prefix, unit;
    the value is normalized via :func:`normalize_number` and ``scale``
    (unit -> factor to ``base``). ``kind`` "incoterm": the term may sit
    anywhere on the line; a line stating two different terms is ambiguous
    and skipped. ``kind`` "text": the matched value is normalized via
    :func:`normalize_text`; ``deny`` lists normalized values that are not
    this attribute (e.g. Incoterms matching a currency word).
    """

    def __init__(self, key: str, rx: re.Pattern, kind: str = "num",
                 base: str | None = None, scale: dict | None = None,
                 group: int = 1, multi: bool = False,
                 deny: frozenset | None = None):
        self.key = key
        self.rx = rx
        self.kind = kind
        self.base = base
        self.scale = scale
        self.group = group
        self.multi = multi
        self.deny = deny

    def match(self, line: str):
        """(normalized_value, display) for this attribute on ``line``."""
        if self.kind == "num":
            m = self.rx.search(line)
            if m is None:
                return None
            unit = (
                m.group(2) if (m.lastindex or 0) >= 2 and m.group(2) else ""
            ).casefold()
            factor = (self.scale or {}).get(unit, 1.0)
            value = normalize_number(m.group(1), factor)
            display = f"{value:g}" + (f" {self.base}" if self.base else "")
            return str(value), display
        if self.kind == "incoterm":
            found: list[str] = []
            for m in self.rx.finditer(line):
                v = normalize_text(m.group(1))
                if v not in found:
                    found.append(v)
            if len(found) != 1:
                return None
            return found[0], found[0].upper()
        m = self.rx.search(line)
        if m is None:
            return None
        raw = m.group(self.group) or (
            m.group(2) if (m.lastindex or 0) >= 2 else None)
        if not raw:
            return None
        value = normalize_text(raw)
        if self.deny is not None and value in self.deny:
            return None
        return value, raw.strip().upper()


_TIME_DAYS = {"day": 1.0, "days": 1.0, "week": 7.0, "weeks": 7.0}
_TIME_MONTHS = {
    "month": 1.0, "months": 1.0, "year": 12.0, "years": 12.0,
    "yr": 12.0, "yrs": 12.0,
}
_CURRENT_A = {"a": 1.0, "ka": 1e3, "ma": 1e6, "ua": 1e-3}
_CURRENT_KA = {"a": 1e-3, "ka": 1.0, "ma": 1e3}
_POWER_KW = {"w": 1e-3, "kw": 1.0, "mw": 1e3}
_VOLT_V = {"v": 1.0, "kv": 1e3, "mv": 1e6, "uv": 1e-3}

_INCOTERM_RE = re.compile(
    r"\b(FOB|FCA|CPT|CIP|DDP|DAP|EXW|DEQ|DES|DDU)\b", re.I)
_CURRENCY_DENY = frozenset({
    "usa", "fob", "ddp", "cip", "exw", "fca", "dap", "cpt",
    "aro", "fat", "sat", "nic", "tbd", "tba", "vat", "tax",
})

_CONTRADICTION_SPECS: tuple[_AttrSpec, ...] = (
    # Money (no unit; thousands separators are dropped).
    _AttrSpec("total", re.compile(r"\bTOTAL:\s*(" + _NUM + r")")),
    _AttrSpec("subtotal", re.compile(r"\bSubtotal:\s*(" + _NUM + r")", re.I)),
    # Time, normalized to the base unit (weeks -> days, years -> months).
    _AttrSpec("warranty_months", re.compile(
        r"warrant\w*[^.\n]{0,60}?(?<![\d.,])(\d{1,3}(?:\.\d+)?)\s*"
        r"(months?|years?|yrs?|yr)\b", re.I),
        base="months", scale=_TIME_MONTHS),
    _AttrSpec("validity_days", re.compile(
        r"valid[^.\n]{0,40}?(?<![\d.,])(\d{1,3}(?:\.\d+)?)\s*"
        r"(days?|weeks?)\b", re.I),
        base="days", scale=_TIME_DAYS),
    _AttrSpec("lead_time_days", re.compile(
        r"(?:lead time|deliver\w*)[^.\n]{0,40}?(?<![\d.,])"
        r"(\d{1,3}(?:\.\d+)?)\s*(days?|weeks?)\b", re.I),
        base="days", scale=_TIME_DAYS),
    # Electrical, normalized to the base unit (kA -> A, kW -> W, ...).
    _AttrSpec("bus_rating_a", re.compile(
        r"bus[^.\n]{0,60}?(?<![\d.,])(" + _NUM_M + r")\s*"
        r"(" + _SI + r"?A)\b", re.I),
        base="A", scale=_CURRENT_A),
    _AttrSpec("bus_rating_a", re.compile(
        r"\((" + _NUM_M + r")\s*(" + _SI + r"?A)\s+bus\)",
        re.I),
        base="A", scale=_CURRENT_A),
    _AttrSpec("short_circuit_kA", re.compile(
        r"short-circuit[^.\n]{0,60}?(?<![\d.,])(" + _NUM_M + r")\s*"
        r"(" + _SI + r"?A)\b", re.I),
        base="kA", scale=_CURRENT_KA),
    _AttrSpec("load_capacity_kw", re.compile(
        r"load capacity[^.\n]{0,60}?(?<![\d.,])"
        r"(" + _NUM_M + r")\s*((?:k|M|G|m)?W)\b",
        re.I),
        base="kW", scale=_POWER_KW),
    _AttrSpec("rated_voltage", re.compile(
        r"rated voltage[^.\n]{0,30}?(?<![\d.,])(" + _NUM_M + r")\s*"
        r"(" + _SI + r"?V)\b", re.I),
        base="V", scale=_VOLT_V),
    # Commercial text attributes (case/whitespace normalization).
    _AttrSpec("incoterm", _INCOTERM_RE, kind="incoterm"),
    _AttrSpec("currency", re.compile(
        r"\b(?:prices|amounts|totals?)\s+(?:are\s+)?in\s+([A-Za-z]{3})\b"
        r"|\bcurrency\s*:?\s*([A-Za-z]{3})\b", re.I),
        kind="text", deny=_CURRENCY_DENY),
)


_SUMMARY_HEADING_RE = re.compile(
    r"^\s*(?:\d{1,2}\.?\s*)?(?:bid\s+|bidder\s+|proposal\s+|offer\s+)?"
    r"summary\b", re.I)
_PRICE_TABLE_HEADING_RE = re.compile(
    r"^\s*(?:\d{1,2}\.?\s*)?(?:price\s+(?:table|schedule|summary)|pricing)\b",
    re.I)
_TOTAL_LINE_RE = re.compile(r"^\s*TOTAL\b")


def page_role(text: str) -> str:
    """Classify a page: 'summary', 'price table', or 'detail'.

    Heading-driven, never guessed: 'summary' only for a summary heading,
    'price table' only for a price-table heading or a TOTAL line;
    everything else is detail.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if any(_SUMMARY_HEADING_RE.match(line) for line in lines):
        return "summary"
    if any(
        _PRICE_TABLE_HEADING_RE.match(line) or _TOTAL_LINE_RE.match(line)
        for line in lines
    ):
        return "price table"
    return "detail"


def rule_contradictions(store, doc_id: str, ctx: BidContext) -> list[Finding]:
    """Same attribute stated with different values on different pages.

    Every repeated commercial/technical attribute in
    ``_CONTRADICTION_SPECS`` (total, subtotal, warranty, validity, lead
    time, bus rating, short-circuit rating, load capacity, rated voltage,
    Incoterm, currency) is compared across the summary, price-table, and
    detail pages of the bid. Numeric values are compared after
    normalization to the attribute's base unit (units) with thousands
    separators dropped; text values after case/whitespace normalization —
    "4,000 A" == "4000 A" == "4.0 kA" and "DDP" == " ddp " are compatible
    restatements, not contradictions. An attribute with two or more
    distinct normalized values on two or more distinct pages is a conflict:
    the first line stating each value is a Finding quote (both sides
    quoted), and ``make_finding`` verifies every quote — one that fails
    downgrades the Finding to ``unverified``; it is never asserted.
    """
    first: dict[str, dict[str, tuple[int, str, str, str]]] = {}
    roles: dict[int, str] = {}
    for page, line in _lines(store, doc_id):
        role = roles.get(page)
        if role is None:
            role = page_role(store.get_page(doc_id, page))
            roles[page] = role
        for spec in _CONTRADICTION_SPECS:
            hit = spec.match(line)
            if hit is None:
                continue
            value, display = hit
            slot = first.setdefault(spec.key, {})
            if value not in slot:
                slot[value] = (page, line, display, role)
    out: list[Finding] = []
    for key in sorted(first):
        slot = first[key]
        pages = {page for page, _l, _d, _r in slot.values()}
        if len(slot) < 2 or len(pages) < 2:
            continue
        entries = sorted(slot.values(), key=lambda e: (e[0], e[1]))
        parts = ", ".join(
            f"{display} ({role}, page {page})"
            for page, _line, display, role in entries
        )
        evidence = [(page, line) for page, line, _d, _r in entries]
        out.append(make_finding(
            store, doc_id, FAMILY_CONTRADICTION, "conflict",
            f"Contradiction: {key} stated as {parts}",
            evidence,
            action="Ask the vendor to correct the contradictory pages "
                   "before award.",
        ))
    return out


# --------------------------------------------------------------------------
# the pass
# --------------------------------------------------------------------------

RULES = (
    rule_hidden_exclusions,
    rule_deferred_pricing,
    rule_substitution,
    rule_freight,
    rule_validity,
    rule_escalation,
    rule_warranty,
    rule_lead_time,
    rule_front_loaded_payment,
    rule_contradictions,
)


# --------------------------------------------------------------------------
# LLM pass: exceptions / fine print (T117)
# --------------------------------------------------------------------------

class FindingCandidate(BidModel):
    """One red-flag candidate returned by the model.

    ``quote`` must be copied word-for-word from ``page``; anything else is a
    paraphrase and is dropped by the verifier, never accepted.
    """

    quote: str
    page: int = Field(ge=1)
    type: Literal["exclusion", "deviation", "risk", "conflict", "info"]
    summary: str = ""
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    action: str = ""


class LLMRedFlagCandidates(BidModel):
    """The finding schema the model answers with (one call per document)."""

    candidates: list[FindingCandidate] = Field(default_factory=list)


class LLMRedFlagResult(BidModel):
    """Outcome of the LLM red-flag pass over one bid document.

    ``findings`` holds only candidates whose quote verified on the cited
    page; ``dropped_unverified`` counts the candidates dropped for an empty,
    off-page, or failing quote. Nothing dropped is ever returned, so a
    failed quote never reaches the findings as verified.
    """

    findings: list[Finding] = Field(default_factory=list)
    dropped_unverified: int = 0
    pages_considered: list[int] = Field(default_factory=list)


_LLM_SYSTEM = (
    "You check a vendor bid document for commercial red flags. "
    "Report only statements that exist verbatim on the cited page; copy "
    "each quote exactly as written, never paraphrase or translate. "
    "If nothing applies, return an empty candidate list."
)

# The docstore-search query that selects the clarifications / exceptions /
# assumptions / terms pages (docstore matches whole words as substrings of
# the normalized page text).
_FINE_PRINT_QUERY = (
    "clarification clarifications exception exceptions assumption assumptions "
    "terms conditions excluded fine print"
)


def select_fine_print_pages(
    store, doc_id: str, max_pages: int = 10
) -> list[int]:
    """Pages the docstore search selects for the LLM pass.

    ``store.search`` ranks every page that answers the clarifications /
    exceptions / assumptions / terms query; the first ``max_pages`` win,
    best hits first. If no page answers the query (fine print without those
    headings) every non-empty page is read instead, so the pass never
    silently skips the document.
    """
    pages: list[int] = []
    try:
        hits = store.search(doc_id, _FINE_PRINT_QUERY)
    except AttributeError:
        hits = []
    for page, _snippet in hits:
        if page not in pages:
            pages.append(page)
    if not pages:
        for page in range(1, store.page_count(doc_id) + 1):
            if (store.get_page(doc_id, page) or "").strip():
                pages.append(page)
    return pages[:max_pages]


def _llm_prompt(
    doc_id: str, pages: list[int], texts: dict[int, str], row_labels: Sequence[str]
) -> str:
    """User prompt: page text + checklist row labels only.

    Never a project name, never an answer, never an expected flag. The
    finding schema travels with the system message via ``complete_json``.
    """
    blocks = [
        "Review this vendor bid document for commercial red flags.",
        "A red flag is a statement that excludes scope, leaves a price or "
        "term incomplete, or carries commercial risk for the buyer.",
        "For each candidate give a word-for-word quote from the cited page, "
        "the page number, a short summary, and your confidence in 0..1.",
    ]
    labels = [(label or "").strip() for label in row_labels]
    if any(labels):
        blocks.extend(["", "Checklist row labels:"])
        blocks.extend(f"- {label}" for label in labels if label)
    blocks.extend(["", f"Document: {doc_id}"])
    for page in pages:
        blocks.extend(["", f"[page {page}]", texts[page]])
    return "\n".join(blocks)


def _llm_candidates_to_findings(
    candidates: list[FindingCandidate], store, doc_id: str, pages: set[int]
) -> tuple[list[Finding], int]:
    """Verify every candidate quote; drop and count anything that fails.

    A candidate is dropped (and counted) when its quote is empty, its page
    is outside the pages the pass read, or ``common.verify`` does not find
    the quote on the cited page. Kept candidates become ``Finding`` objects
    whose status/confidence come from ``common.confidence`` on the model
    score plus the verifier result.
    """
    findings: list[Finding] = []
    dropped = 0
    seen: set[tuple[int, str]] = set()
    for cand in candidates:
        quote = (cand.quote or "").strip()
        if not quote or cand.page not in pages:
            dropped += 1
            continue
        key = (cand.page, _verify.normalize(quote))
        if key in seen:
            continue
        check = _verify.verify(
            Evidence(doc_id=doc_id, page=cand.page, quote=quote), store
        )
        if not check.verified:
            dropped += 1
            continue
        seen.add(key)
        confidence, status = _confidence.combine(cand.confidence, verified=True)
        digest = hashlib.sha1(f"{doc_id}|{key[0]}|{key[1]}".encode("utf-8")).hexdigest()[:8]
        findings.append(Finding(
            finding_id=f"rf-llm-{digest}",
            type=cand.type,
            summary=(cand.summary or "").strip() or f"Red flag: {quote}",
            status=status,
            confidence=confidence,
            evidence=[Evidence(doc_id=doc_id, page=cand.page, quote=quote,
                               verified=True)],
            specialist="bid_leveler",
            recommended_action=(cand.action or "").strip()
            or "Confirm the flagged term with the vendor.",
        ))
    return findings, dropped


def run_llm_red_flags(
    store, doc_id: str,
    *, job_id: str = "", row_labels: Sequence[str] = (),
    tracker=None, max_pages: int = 10,
) -> LLMRedFlagResult:
    """One LLM pass over the exceptions / fine-print pages of one bid.

    Pages are selected by ``store.search`` (clarifications / exceptions /
    assumptions / terms). The prompt carries only the selected page text,
    checklist row labels, and the candidate schema — never a project name,
    an answer, or an expected flag. Every candidate quote is checked with
    ``common.verify``; a failed quote is dropped, counted in
    ``dropped_unverified``, and never returned. The model is called exactly
    once per document.
    """
    pages = select_fine_print_pages(store, doc_id, max_pages=max_pages)
    if not pages:
        return LLMRedFlagResult()
    texts = {page: store.get_page(doc_id, page) for page in pages}
    prompt = _llm_prompt(doc_id, pages, texts, row_labels)
    answer = _llm.complete_json(
        prompt,
        LLMRedFlagCandidates,
        system=_LLM_SYSTEM,
        agent="bid_leveler.redflags",
        job_id=job_id,
        tracker=tracker,
    )
    findings, dropped = _llm_candidates_to_findings(
        answer.candidates, store, doc_id, set(pages)
    )
    return LLMRedFlagResult(
        findings=findings,
        dropped_unverified=dropped,
        pages_considered=pages,
    )


# --------------------------------------------------------------------------
# the pass
# --------------------------------------------------------------------------


def run_red_flags(
    store, doc_id: str, ctx: BidContext | None = None, *,
    use_llm: bool = False, job_id: str = "",
    row_labels: Sequence[str] = (), tracker=None, max_pages: int = 10,
) -> list[Finding]:
    """Run every deterministic red-flag rule, plus the opt-in LLM pass.

    Returns a list of ``common.schemas.Finding`` (never bare strings). A
    rule fires only on a line it located; each quote is checked with
    ``common.verify`` and a failed quote downgrades the Finding to
    ``unverified``. Context-dependent rules contribute nothing unless the
    needed context fields are set. No LLM call; no clock access.

    With ``use_llm=True`` the exceptions / fine-print LLM pass runs over
    the pages ``store.search`` selects and its verified findings are
    appended; candidates whose quote a deterministic rule already cited on
    the same page are not duplicated. The level_bids pipeline calls this
    with ``use_llm=True`` and the checklist row labels.
    """
    ctx = ctx or BidContext()
    findings: list[Finding] = []
    for rule in RULES:
        findings.extend(rule(store, doc_id, ctx))
    if not use_llm:
        return findings
    llm_result = run_llm_red_flags(
        store, doc_id, job_id=job_id, row_labels=row_labels,
        tracker=tracker, max_pages=max_pages,
    )
    known: list[tuple[int, str]] = [
        (e.page, _verify.normalize(e.quote))
        for f in findings
        for e in f.evidence
    ]
    for f in llm_result.findings:
        duplicate = False
        for e in f.evidence:
            nq = _verify.normalize(e.quote)
            if any(
                e.page == page and (nq in nk or nk in nq)
                for page, nk in known
            ):
                duplicate = True
                break
        if duplicate:
            continue
        findings.append(f)
    return findings
