"""Commercial term and date parsing for bid leveling (T114).

Deterministic parsing of the commercial terms that appear in bid cover
letters, price tables, clarification/exception sections, and terms pages:

- absolute dates (ISO ``YYYY-MM-DD``, US ``MM/DD/YYYY`` / ``M/D/YYYY``,
  and spelled US ``March 15, 2027``),
- durations: price validity, warranty/guarantee periods, lead times
  ("valid for 30 days", "warranty 12 months", "lead time 18 weeks"),
- payment milestones ("60% with order", "60% due upon order confirmation",
  "net 30 days from shipment"),
- escalation percentages ("5% escalation", "an escalation of 5% applies"),
- Incoterms ("Delivery is FOB factory", "Delivery is DDP to the job site").

Every parser is a pure function of its input text: no I/O, no model
calls, no clock access. Invalid or ambiguous input returns ``None`` plus a
stable reason string (the ``REASON_*`` constants), never a guessed value.

Date arithmetic uses an explicit as-of date: pass ``as_of=...`` for
deterministic results; when ``as_of`` is omitted, ``as_of_date`` falls
back to today's UTC date. The parsing helpers themselves never call
``datetime.now()``.

Stdlib only: ``datetime``, ``re``, ``calendar``, ``dataclasses``.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

__all__ = [
    "Duration",
    "PaymentTerm",
    "Parsed",
    "Field",
    "PriceItem",
    "OptionItem",
    "BaseScope",
    "PriceTable",
    "TaxItem",
    "CommercialTerms",
    "as_of_date",
    "add_duration",
    "end_date",
    "parse_date",
    "parse_duration",
    "parse_validity",
    "parse_warranty",
    "parse_lead_time",
    "parse_payment",
    "parse_escalation",
    "parse_incoterm",
    "extract_commercial",
    "REASON_EMPTY",
    "REASON_NOT_FOUND",
    "REASON_INVALID_DATE",
    "REASON_MISSING_YEAR",
    "REASON_TBD",
    "REASON_SUBJECT_TO",
    "REASON_VAGUE",
    "REASON_AMBIGUOUS",
    "REASON_NO_UNIT",
    "REASON_NO_PERCENT",
    "REASON_NO_EVENT",
    "REASON_NOT_STATED",
    "REASON_WARRANTY_UNIT",
    "REASON_LEAD_TIME_UNIT",
]

# Stable failure reasons. A Parsed result has value None iff reason is set.
REASON_EMPTY = "empty"
REASON_NOT_FOUND = "not_found"
REASON_INVALID_DATE = "invalid_date"
REASON_MISSING_YEAR = "missing_year"
REASON_TBD = "tbd"
REASON_SUBJECT_TO = "subject_to"
REASON_VAGUE = "vague"
REASON_AMBIGUOUS = "ambiguous"
REASON_NO_UNIT = "no_unit"
REASON_NO_PERCENT = "no_percent"
REASON_NO_EVENT = "no_event"

_UNITS = ("days", "weeks", "months", "years")

_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
    "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
    "november": 11, "december": 12,
}
_MONTHS.update({"jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6,
                "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10,
                "nov": 11, "dec": 12})

# Number-in-words as used in bids ("thirty (30) days", "twelve (12) months").
_WORD_NUMS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
    "twenty-two": 22, "twenty-four": 24, "twenty-six": 26,
    "thirty-one": 31, "thirty-two": 32, "forty-five": 45,
    "forty-eight": 48,
}

_UNIT_RE = re.compile(r"\b(day|week|month|year)s?\b", re.I)
# Tail window before a unit word in which to look for the amount.
# End-anchored: only whitespace and qualifier words ("calendar", "business")
# may sit between the amount and the unit, so a nearby date cannot leak in.
_TAIL = 40
_NUM_TAIL_RE = re.compile(r"(?<![\d,.])(\d{1,3})\s*\)?(?:\s+[A-Za-z]+)*\s*$")
_WORD_TAIL_RE = re.compile(r"\b([a-z]+(?:-[a-z]+)?)(?:\s+[A-Za-z]+)*\s*$", re.I)

_TBD_RE = re.compile(
    r"\btbd\b|\bt\.?b\.?d\.?\b|\btba\b|to be (?:determined|confirmed|decided|agreed)",
    re.I,
)
_VAGUE_RE = re.compile(
    r"\bas required\b|\bas needed\b|as per our standard|per (?:our )?standard terms",
    re.I,
)

_ISO_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_US_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_US_NOYEAR_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})\b(?!\s*/)")
_SPOKEN_RE = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|"
    r"November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+"
    r"(\d{1,2}),?\s+(\d{4})\b",
    re.I,
)
_SPOKEN_NOYEAR_RE = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|"
    r"November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+"
    r"(\d{1,2})\b(?!\s*,?\s*\d{4})",
    re.I,
)

_PCT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
_NET_RE = re.compile(r"\bnet\s+(\d{1,2})\b", re.I)
# Event words, preposition-free ("on/upon/at/against/with ... order|FAT|
# shipment|delivery|acceptance"). The window is bounded by the next percent
# amount, so an event word belongs to the nearest preceding percent.
_EVENTS = (
    ("order", re.compile(r"\border\b", re.I)),
    ("fat", re.compile(r"\bfat\b", re.I)),
    ("shipment", re.compile(r"\bship\w*\b", re.I)),
    ("delivery", re.compile(r"\bdeliver\w*\b", re.I)),
    ("acceptance", re.compile(r"\bacceptance\b", re.I)),
    ("invoice", re.compile(r"\binvoice\w*\b", re.I)),
)
_ESCALATION_PCT_RE = re.compile(
    r"(\d{1,3}(?:\.\d+)?)\s*%\s+(?:[a-z]+\s+){0,2}escalat\w*", re.I)
_ESCALATION_OF_RE = re.compile(r"escalat\w*\s+of\s+(\d{1,3}(?:\.\d+)?)\s*%", re.I)
_INCOTERM_RE = re.compile(
    r"\b(FOB|FCA|CPT|CIP|DDP|DAP|EXW|DEQ|DES|DDU)\b")


@dataclass(frozen=True)
class Duration:
    """A parsed period of time; unit is one of days/weeks/months/years."""

    amount: int
    unit: str  # "days" | "weeks" | "months" | "years"


@dataclass(frozen=True)
class PaymentTerm:
    """One payment milestone.

    For percent milestones: ``percent`` is set, ``event`` is one of
    order/fat/shipment/delivery/acceptance/invoice, ``days`` is None.
    For net terms: ``percent`` is None, ``event`` is "net", ``days`` is set.
    """

    percent: float | None
    event: str
    days: int | None = None


@dataclass(frozen=True)
class Parsed:
    """Outcome of a parser: value on success, else None + a stable reason."""

    value: object
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.value is not None


# --------------------------------------------------------------------------
# as-of date and date arithmetic
# --------------------------------------------------------------------------

def as_of_date(as_of: date | None = None) -> date:
    """Resolve the reference date: the supplied ``as_of`` or today (UTC).

    This is the only place in this module that consults the clock, and only
    when ``as_of`` is not supplied.
    """
    if as_of is None:
        return datetime.now(timezone.utc).date()
    return as_of


def add_duration(base: date, d: Duration) -> date:
    """Pure calendar arithmetic: ``base`` + ``d``.

    days/weeks are exact; months/years are calendar-aware and clamp the day
    to the end of the target month (2024-01-31 + 1 month -> 2024-02-29,
    2023-01-31 + 1 month -> 2023-02-28, 2024-02-29 + 1 year -> 2025-02-28).
    """
    if d.unit == "days":
        return base + timedelta(days=d.amount)
    if d.unit == "weeks":
        return base + timedelta(weeks=d.amount)
    if d.unit == "months":
        total = d.amount
    elif d.unit == "years":
        total = d.amount * 12
    else:
        raise ValueError(f"unknown duration unit: {d.unit!r}")
    year = base.year + (base.month - 1 + total) // 12
    month = (base.month - 1 + total) % 12 + 1
    day = min(base.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def end_date(d: Duration, as_of: date | None = None) -> date:
    """The date ``d`` after the as-of date (default today UTC)."""
    return add_duration(as_of_date(as_of), d)


# --------------------------------------------------------------------------
# shared helpers
# --------------------------------------------------------------------------

def _vague_reason(text: str) -> str | None:
    """Stable reason for text that defers rather than states a value."""
    if _TBD_RE.search(text):
        return REASON_TBD
    if "subject to" in text.lower():
        return REASON_SUBJECT_TO
    if _VAGUE_RE.search(text):
        return REASON_VAGUE
    return None


def _durations_in(text: str) -> list[tuple[int, str]]:
    """All (amount, unit) pairs in text, in text order.

    Handles "30 days", "thirty (30) days", "thirty days", and units
    with an intervening qualifier ("30 calendar days").
    """
    found: list[tuple[int, str]] = []
    for m in _UNIT_RE.finditer(text):
        unit = m.group(1).lower() + "s"
        tail = text[max(0, m.start() - _TAIL):m.start()]
        md = _NUM_TAIL_RE.search(tail)
        if md:
            num = int(md.group(1))
        else:
            mw = _WORD_TAIL_RE.search(tail)
            num = _WORD_NUMS.get(mw.group(1).lower()) if mw else None
        if num is not None:
            found.append((num, unit))
    return found


def _distinct_durations(text: str) -> list[tuple[int, str]]:
    seen: list[tuple[int, str]] = []
    for d in _durations_in(text):
        if d not in seen:
            seen.append(d)
    return seen


def _has_number(text: str) -> bool:
    if re.search(r"\d", text):
        return True
    low = text.lower()
    return any(word in low for word in _WORD_NUMS)


def _first_date(text: str) -> tuple[date | None, str | None]:
    """First absolute date in text: (date|None, failure_reason|None)."""
    candidates: list[tuple[int, int, int, int]] = []
    for m in _ISO_RE.finditer(text):
        candidates.append((m.start(), int(m.group(1)), int(m.group(2)), int(m.group(3))))
    for m in _US_RE.finditer(text):
        candidates.append((m.start(), int(m.group(3)), int(m.group(1)), int(m.group(2))))
    for m in _SPOKEN_RE.finditer(text):
        candidates.append((m.start(), int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2))))
    if candidates:
        candidates.sort(key=lambda c: c[0])
        _, y, mo, d = candidates[0]
        try:
            return date(y, mo, d), None
        except ValueError:
            return None, REASON_INVALID_DATE
    if next(_US_NOYEAR_RE.finditer(text), None) is not None or \
            next(_SPOKEN_NOYEAR_RE.finditer(text), None) is not None:
        return None, REASON_MISSING_YEAR
    return None, None


# --------------------------------------------------------------------------
# dates
# --------------------------------------------------------------------------

def parse_date(text: str) -> Parsed:
    """First absolute date in ``text`` (ISO, US slash, or spelled US).

    The first date in text order wins. Returns (None, REASON_INVALID_DATE)
    for a date-shaped but impossible calendar date, (None,
    REASON_MISSING_YEAR) for a year-less date, (None, REASON_NOT_FOUND)
    when no date is present.
    """
    if not text or not text.strip():
        return Parsed(None, REASON_EMPTY)
    value, reason = _first_date(text)
    if reason is not None:
        return Parsed(None, reason)
    if value is None:
        return Parsed(None, REASON_NOT_FOUND)
    return Parsed(value)


# --------------------------------------------------------------------------
# durations
# --------------------------------------------------------------------------

def parse_duration(text: str) -> Parsed:
    """A duration in ``text`` ("30 days", "18 weeks", "12 months", "2 years").

    Two different durations in one text is ambiguous, not a guess.
    """
    if not text or not text.strip():
        return Parsed(None, REASON_EMPTY)
    reason = _vague_reason(text)
    if reason:
        return Parsed(None, reason)
    distinct = _distinct_durations(text)
    if not distinct:
        if _has_number(text):
            return Parsed(None, REASON_NO_UNIT)
        return Parsed(None, REASON_NOT_FOUND)
    if len(distinct) > 1:
        return Parsed(None, REASON_AMBIGUOUS)
    amount, unit = distinct[0]
    return Parsed(Duration(amount, unit))


_VALIDITY_CONTEXT_RE = re.compile(
    r"valid|validity|stand for|stands for|standing|good for|expir\w*|expires?\b", re.I)


def parse_validity(text: str) -> Parsed:
    """Price validity: a duration ("valid for 30 days") or an absolute
    end date ("valid until March 15, 2027"). Both in one text is
    ambiguous."""
    if not text or not text.strip():
        return Parsed(None, REASON_EMPTY)
    if not _VALIDITY_CONTEXT_RE.search(text):
        return Parsed(None, REASON_NOT_FOUND)
    reason = _vague_reason(text)
    if reason:
        return Parsed(None, reason)
    distinct = _distinct_durations(text)
    value_date, date_reason = _first_date(text)
    if date_reason is not None:
        return Parsed(None, date_reason)
    if len(distinct) > 1:
        return Parsed(None, REASON_AMBIGUOUS)
    if distinct and value_date is not None:
        return Parsed(None, REASON_AMBIGUOUS)
    if distinct:
        amount, unit = distinct[0]
        return Parsed(Duration(amount, unit))
    if value_date is not None:
        return Parsed(value_date)
    if _has_number(text):
        return Parsed(None, REASON_NO_UNIT)
    return Parsed(None, REASON_NOT_FOUND)


_WARRANTY_CONTEXT_RE = re.compile(r"warran\w*|guarantee\w*", re.I)


def parse_warranty(text: str) -> Parsed:
    """Warranty/guarantee period as a duration ("warranty 12 months").

    "12 months from delivery or 18 months from shipment" is ambiguous.
    """
    if not text or not text.strip():
        return Parsed(None, REASON_EMPTY)
    if not _WARRANTY_CONTEXT_RE.search(text):
        return Parsed(None, REASON_NOT_FOUND)
    reason = _vague_reason(text)
    if reason:
        return Parsed(None, reason)
    distinct = _distinct_durations(text)
    if not distinct:
        if _has_number(text):
            return Parsed(None, REASON_NO_UNIT)
        return Parsed(None, REASON_NOT_FOUND)
    if len(distinct) > 1:
        return Parsed(None, REASON_AMBIGUOUS)
    amount, unit = distinct[0]
    return Parsed(Duration(amount, unit))


_LEAD_TIME_CONTEXT_RE = re.compile(r"lead[- ]time|deliver\w*", re.I)


def parse_lead_time(text: str) -> Parsed:
    """Lead time / delivery time as a duration ("lead time 18 weeks",
    "Delivery: 16 weeks ARO from order placement")."""
    if not text or not text.strip():
        return Parsed(None, REASON_EMPTY)
    if not _LEAD_TIME_CONTEXT_RE.search(text):
        return Parsed(None, REASON_NOT_FOUND)
    reason = _vague_reason(text)
    if reason:
        return Parsed(None, reason)
    distinct = _distinct_durations(text)
    if not distinct:
        if _has_number(text):
            return Parsed(None, REASON_NO_UNIT)
        return Parsed(None, REASON_NOT_FOUND)
    if len(distinct) > 1:
        return Parsed(None, REASON_AMBIGUOUS)
    amount, unit = distinct[0]
    return Parsed(Duration(amount, unit))


# --------------------------------------------------------------------------
# payment and escalation
# --------------------------------------------------------------------------

def parse_payment(text: str) -> Parsed:
    """Payment milestones in ``text``.

    Returns the list of PaymentTerm in text order:
    "60% with order" -> PaymentTerm(60.0, "order");
    "net 30 days from shipment" -> PaymentTerm(None, "net", 30).
    A percent with no recognizable event and no net term -> REASON_NO_EVENT.

    Event words are matched preposition-free ("on/upon/at/against ... order"),
    in the window between the percent amount and the next percent amount.
    """
    if not text or not text.strip():
        return Parsed(None, REASON_EMPTY)
    reason = _vague_reason(text)
    if reason:
        return Parsed(None, reason)
    pcts = list(_PCT_RE.finditer(text))
    terms: list[tuple[int, PaymentTerm]] = []
    for i, m in enumerate(pcts):
        start = m.end()
        stop = pcts[i + 1].start() if i + 1 < len(pcts) else len(text)
        window = text[start:min(stop, start + 80)]
        hits = [(mm.start(), name) for name, rx in _EVENTS for mm in rx.finditer(window)]
        if not hits:
            continue
        hits.sort()
        terms.append((m.start(), PaymentTerm(float(m.group(1)), hits[0][1])))
    for m in _NET_RE.finditer(text):
        terms.append((m.start(), PaymentTerm(None, "net", int(m.group(1)))))
    if not terms:
        if pcts:
            return Parsed(None, REASON_NO_EVENT)
        return Parsed(None, REASON_NOT_FOUND)
    terms.sort(key=lambda t: t[0])
    return Parsed([t for _, t in terms])


def parse_escalation(text: str) -> Parsed:
    """Escalation percentage as a float ("5% escalation", "an escalation
    of 5% applies"). Two different percentages is ambiguous."""
    if not text or not text.strip():
        return Parsed(None, REASON_EMPTY)
    if not re.search(r"escalat\w*", text, re.I):
        return Parsed(None, REASON_NOT_FOUND)
    if _TBD_RE.search(text):
        return Parsed(None, REASON_TBD)
    if _VAGUE_RE.search(text):
        return Parsed(None, REASON_VAGUE)
    values: list[float] = []
    for rx in (_ESCALATION_PCT_RE, _ESCALATION_OF_RE):
        for m in rx.finditer(text):
            v = float(m.group(1))
            if v not in values:
                values.append(v)
    if not values:
        return Parsed(None, REASON_NO_PERCENT)
    if len(values) > 1:
        return Parsed(None, REASON_AMBIGUOUS)
    return Parsed(values[0])


def parse_incoterm(text: str) -> Parsed:
    """Incoterm in ``text`` ("FOB", "DDP", ...). Two different terms in
    one text is ambiguous."""
    if not text or not text.strip():
        return Parsed(None, REASON_EMPTY)
    found: list[str] = []
    for m in _INCOTERM_RE.finditer(text):
        term = m.group(1)
        if term not in found:
            found.append(term)
    if not found:
        return Parsed(None, REASON_NOT_FOUND)
    if len(found) > 1:
        return Parsed(None, REASON_AMBIGUOUS)
    return Parsed(found[0])


# --------------------------------------------------------------------------
# whole-document commercial extraction (T115)
# --------------------------------------------------------------------------

REASON_NOT_STATED = "not_stated"
REASON_WARRANTY_UNIT = "warranty_unit_not_months"
REASON_LEAD_TIME_UNIT = "lead_time_unit_not_days"

_FREIGHT_MAP = {
    "DDP": "delivered", "DAP": "delivered", "CPT": "delivered",
    "CIP": "delivered", "DEQ": "delivered", "DES": "delivered",
    "DDU": "delivered",
    "FOB": "excluded", "FCA": "excluded", "EXW": "excluded",
}

# Price table lines.
# A total line as vendors really write it: 'TOTAL: 15,635,000 INR (incl. GST; excl. options)',
# 'Grand Total - Rs. 1,56,35,000', 'Total Price (USD): $1,234,567'. The amount may use
# western (1,234,567) or Indian (12,34,567) grouping, with a currency before or after it.
_CURRENCY = r"(?:INR|Rs\.?|USD|EUR|GBP|US\$|[$€£₹])"
_AMOUNT = r"(\d{1,3}(?:,\d{2,3})*(?:\.\d+)?|\d+(?:\.\d+)?)"
_TOTAL_RE = re.compile(
    r"^\s*(?:GRAND\s+)?TOTAL(?:\s+(?:PRICE|BID\s+PRICE|QUOTED\s+PRICE|AMOUNT|COST|CONTRACT\s+PRICE|VALUE))?\b\s*"
    r"(?:\([^)]*\))?\s*[:\-]?\s*" + _CURRENCY + r"?\s*" + _AMOUNT + r"(?:\s*" + _CURRENCY + r")?\b(?:\s.*)?$",
    re.IGNORECASE)
_SUBTOTAL_RE = re.compile(
    r"^\s*Subtotal\b\s*(?:\([^)]*\))?\s*:?\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?)\s*$",
    re.I)
_ITEM_RE = re.compile(
    r"^\s*(\d{1,3}(?:\.\d{1,2})?)\s{2,}"
    r"(.+?)\s{2,}"
    r"(\d+)\s*"
    r"(?:(LS|EA|LOT|SET|UNIT|SRV)\b\s+)?"
    r"(?:(\d{1,3}(?:,\d{3})*(?:\.\d+)?)\s{2,})?"
    r"(\d{1,3}(?:,\d{3})*(?:\.\d+)?|N\.?I\.?C\.?|T\.?B\.?D\.?|TBA)\s*$")
_AMOUNT_RE = re.compile(r"\d{1,3}(?:,\d{3})*(?:\.\d+)?")
_TAX_LINE_RE = re.compile(
    r"^\s*(Sales tax|VAT|Value added tax|Other taxes|Taxes)\b"
    r"\s*(?:\(\s*(\d+(?:\.\d+)?)\s*%?\s*\))?\s*:?\s*"
    r"(\d{1,3}(?:,\d{3})*(?:\.\d+)?)\s*$", re.I)
_NO_TAX_RE = re.compile(
    r"\bno\s+(?:sales\s+)?taxes?\b"
    r"|\btaxes?\s+(?:are|is)\s+(?:included|not\s+applicable|not\s+charged)\b"
    r"|\b(?:exclusive|excludes)\w*\s+of\s+(?:all\s+)?taxes?\b", re.I)
_CURRENCY_RE = re.compile(
    r"\b(?:all\s+)?(?:prices|amounts)\s+(?:(?:are\s+)?in\s+)?([A-Za-z]{3})\b"
    r"|\bcurrency\s*:?\s*([A-Za-z]{3})\b", re.I)
_CURRENCY_DENY = {
    "USA", "FOB", "DDP", "CIF", "EXW", "FCA", "DAP", "CPT", "CIP",
    "ARO", "FAT", "SAT", "NIC", "TBD", "TBA", "VAT", "TAX",
}
_OPTIONS_HEADING_RE = re.compile(
    r"^\s*(?:\d{1,2}\.?\s*)?(?:options?|alternatives?|optional\s+items?)\b", re.I)

# Section / heading structure.
_PAYMENT_HEADING_RE = re.compile(r"^\s*(?:\d{1,2}(?:\.\d+)?\.?\s*)?PAYMENT\b")
_VALIDITY_HEADING_RE = re.compile(r"^\s*(?:\d{1,2}(?:\.\d+)?\.?\s*)?(?:PRICE\s+)?VALIDITY\b")
_WARRANTY_HEADING_RE = re.compile(r"^\s*(?:\d{1,2}(?:\.\d+)?\.?\s*)?(?:WARRANTY|GUARANTEE)\b")
_LEAD_TIME_HEADING_RE = re.compile(
    r"^\s*(?:\d{1,2}(?:\.\d+)?\.?\s*)?(?:DELIVERY(?:\s+SCHEDULE)?|LEAD\s+TIME)\b")
_SECTION_HEADING_RE = re.compile(r"^\s*(?:\d{1,2}(?:\.\d+)?\.?\s+[A-Z]\w*|[A-Z][A-Z\s]{3,})$")
_PAYMENT_LINE_RE = re.compile(
    r"\bpay\w*|\bmilestone\b|net\s+\d{1,2}\b|progress payment", re.I)

# Partial shipment stance.
_PARTIAL_RE = re.compile(r"\bpartial\s+(?:shipments?|deliver(?:y|ies))\b", re.I)
_PARTIAL_NEG_RE = re.compile(
    r"\bno\s+partial\s+(?:shipments?|deliver(?:y|ies))\b"
    r"|partial\s+(?:shipments?|deliver(?:y|ies))\b[^.]*?\b(?:not|will\s+not|shall\s+not)\b"
    r"|partial\s+(?:shipments?|deliver(?:y|ies))\b[^.]*?\b(?:prohibited|excluded)\b",
    re.I)
_PARTIAL_POS_RE = re.compile(
    r"partial\s+(?:shipments?|deliver(?:y|ies))\b[^.]*?\b(?:permitted|allowed|acceptable|accepted)\b",
    re.I)

_DEFERRED_REASONS = {
    REASON_TBD, REASON_SUBJECT_TO, REASON_VAGUE, REASON_AMBIGUOUS,
    REASON_NO_UNIT, REASON_INVALID_DATE, REASON_MISSING_YEAR,
    REASON_NO_PERCENT, REASON_NO_EVENT,
}


@dataclass(frozen=True)
class Field:
    """One extracted commercial field: value or None + a stable reason.

    ``page``/``quote`` record the source line the field was read from, so
    every value can be checked with ``common.verify``. Missing fields are
    ``value=None`` with a reason — never a defaulted value.
    """

    value: object
    reason: str = ""
    page: int | None = None
    quote: str | None = None

    @property
    def ok(self) -> bool:
        return self.value is not None


@dataclass(frozen=True)
class PriceItem:
    """One numbered line of the price table (base scope)."""

    number: str
    description: str
    qty: int
    unit: str | None
    amount: float
    page: int
    quote: str
    unit_price: float | None = None


@dataclass(frozen=True)
class OptionItem:
    """A separately priced / not-yet-priced option outside the base total.

    ``amount`` is None for N.I.C./TBD lines (priced at order time).
    """

    description: str
    amount: float | None
    page: int
    quote: str


@dataclass(frozen=True)
class BaseScope:
    """Base-scope total (the stated subtotal) vs separately priced options."""

    base_total: float | None
    options: tuple  # tuple[OptionItem, ...]


@dataclass(frozen=True)
class PriceTable:
    """Deterministic parse of the bid's price table."""

    page: int
    items: tuple  # tuple[PriceItem, ...]
    subtotal: float | None
    subtotal_quote: str | None
    total: float | None
    total_quote: str | None
    options: tuple = ()  # tuple[OptionItem, ...]


@dataclass(frozen=True)
class TaxItem:
    label: str
    rate_pct: float | None
    amount: float
    page: int
    quote: str


@dataclass(frozen=True)
class CommercialTerms:
    """All commercial fields extracted from one bid document."""

    doc_id: str
    as_of: date
    price: Field
    currency: Field
    incoterm: Field
    freight: Field
    taxes: Field
    validity_date: Field
    payment_milestones: Field
    escalation: Field
    warranty_months: Field
    lead_time_days: Field
    partial_shipment: Field
    base_vs_options: Field
    price_table: PriceTable | None = None


def _page_lines(pages: dict[int, str]):
    for p in sorted(pages):
        for line in pages[p].splitlines():
            yield p, line


def _first_ok(parser, pages: dict[int, str]):
    for p in sorted(pages):
        r = parser(pages[p])
        if r.ok:
            return p, r
    return None


def _line_quote(page_text: str, parser) -> str | None:
    for line in page_text.splitlines():
        if parser(line).ok:
            return line.strip()
    return None


def _context_line(page_text: str, context_re) -> str | None:
    for line in page_text.splitlines():
        if context_re.search(line):
            return line.strip()
    return None


def _unresolved_field(parser, pages: dict[int, str], context_re=None,
                      gate: bool = False) -> Field:
    """Build the not-ok Field for a page-scanned parser.

    Prefers the first line that parses to a *deferred* reason (tbd,
    subject_to, vague, ambiguous, no_unit, ...), then the first line that
    parses ok on its own, then the first line that merely mentions the
    context. Never invents a value.
    """
    for p in sorted(pages):
        for line in pages[p].splitlines():
            if _SECTION_HEADING_RE.match(line):
                continue
            if gate and context_re is not None and not context_re.search(line):
                continue
            r = parser(line)
            if r.ok or not r.reason:
                continue
            if r.reason in _DEFERRED_REASONS:
                return Field(None, r.reason, p, line.strip())
    for p in sorted(pages):
        for line in pages[p].splitlines():
            if gate and context_re is not None and not context_re.search(line):
                continue
            if parser(line).ok:
                return Field(None, REASON_AMBIGUOUS, p, line.strip())
    if context_re is not None:
        for p in sorted(pages):
            for line in pages[p].splitlines():
                if context_re.search(line):
                    return Field(None, REASON_NOT_FOUND, p, line.strip())
    return Field(None, REASON_NOT_FOUND)


def _parse_price_table(pages: dict[int, str]) -> PriceTable | None:
    """Deterministic price-table parse from the TOTAL/Subtotal page."""
    table_page = None
    for p in sorted(pages):
        for line in pages[p].splitlines():
            if _TOTAL_RE.match(line) or _SUBTOTAL_RE.match(line):
                table_page = p
                break
        if table_page is not None:
            break
    if table_page is None:
        return None
    items: list[PriceItem] = []
    options: list[OptionItem] = []
    subtotal = None
    subtotal_quote = None
    total = None
    total_quote = None
    in_options = False
    for line in pages[table_page].splitlines():
        if _TOTAL_RE.match(line):
            m = _TOTAL_RE.match(line)
            total = float(m.group(1).replace(",", ""))
            total_quote = line.strip()
            continue
        m = _SUBTOTAL_RE.match(line)
        if m:
            subtotal = float(m.group(1).replace(",", ""))
            subtotal_quote = line.strip()
            continue
        if _OPTIONS_HEADING_RE.match(line):
            in_options = True
            continue
        mi = _ITEM_RE.match(line)
        if not mi:
            continue
        num, desc, qty, unit, unit_price, amount = mi.groups()
        quote = line.strip()
        if _AMOUNT_RE.fullmatch(amount):
            amt = float(amount.replace(",", ""))
            up = float(unit_price.replace(",", "")) if unit_price else None
            if in_options or "optional" in desc.lower() \
                    or "at additional cost" in desc.lower():
                options.append(OptionItem(desc, amt, table_page, quote))
            else:
                items.append(PriceItem(num, desc, int(qty), unit, amt,
                                        table_page, quote, unit_price=up))
        else:
            options.append(OptionItem(desc, None, table_page, quote))
    return PriceTable(table_page, tuple(items), subtotal, subtotal_quote,
                      total, total_quote, tuple(options))


def _price_field(pages: dict[int, str]) -> Field:
    for p, line in _page_lines(pages):
        m = _TOTAL_RE.match(line)
        if m:
            value = float(m.group(1).replace(",", ""))
            if value < 100:  # "Total: 3 years" is not a price
                continue
            return Field(value, page=p, quote=line.strip())
    return Field(None, REASON_NOT_FOUND)


def _currency_field(pages: dict[int, str]) -> Field:
    for p, line in _page_lines(pages):
        for m in _CURRENCY_RE.finditer(line):
            code = m.group(1) or m.group(2)
            if code and code.isupper() and code not in _CURRENCY_DENY:
                return Field(code, page=p, quote=line.strip())
    return Field(None, REASON_NOT_FOUND)


def _taxes_field(pages: dict[int, str]) -> Field:
    taxes: list[TaxItem] = []
    no_tax: tuple[int, str] | None = None
    for p, line in _page_lines(pages):
        m = _TAX_LINE_RE.match(line)
        if m:
            taxes.append(TaxItem(
                m.group(1).lower(),
                float(m.group(2)) if m.group(2) else None,
                float(m.group(3).replace(",", "")), p, line.strip()))
            continue
        if no_tax is None and _NO_TAX_RE.search(line):
            no_tax = (p, line.strip())
    if taxes:
        return Field(list(taxes), page=taxes[0].page, quote=taxes[0].quote)
    if no_tax is not None:
        return Field([], page=no_tax[0], quote=no_tax[1])
    return Field(None, REASON_NOT_STATED)


def _incoterm_field(pages: dict[int, str]) -> tuple[Field, tuple | None]:
    hit = _first_ok(parse_incoterm, pages)
    if hit is None:
        return Field(None, REASON_NOT_FOUND), None
    p, r = hit
    quote = _line_quote(pages[p], parse_incoterm)
    return Field(r.value, page=p, quote=quote), hit


def _freight_field(pages: dict[int, str]) -> Field:
    hit = _first_ok(parse_incoterm, pages)
    if hit is None:
        return Field(None, REASON_NOT_FOUND)
    p, r = hit
    quote = _line_quote(pages[p], parse_incoterm)
    return Field(_FREIGHT_MAP[r.value], page=p, quote=quote)


def _iter_sections(pages: dict[int, str], heading_re):
    """Yield (page, heading_and_body_text, body_text) for matching sections."""
    for p in sorted(pages):
        lines = pages[p].splitlines()
        for i, line in enumerate(lines):
            if heading_re.match(line):
                end = len(lines)
                for j in range(i + 1, len(lines)):
                    if _SECTION_HEADING_RE.match(lines[j]):
                        end = j
                        break
                full = "\n".join(lines[i:end])
                body = "\n".join(lines[i + 1:end])
                yield p, full, body


def _first_section_or_line(parser, pages: dict[int, str], heading_re,
                           context_re) -> tuple[int, Parsed, str | None] | None:
    """Try matching sections (body first, then full), then context-matched lines."""
    for p, full, body in _iter_sections(pages, heading_re):
        text = body.strip() or full
        r = parser(text)
        if r.ok:
            quote = _line_quote(body, parser) or _line_quote(full, parser) \
                or _context_line(full, context_re)
            return p, r, quote
    for p in sorted(pages):
        for line in pages[p].splitlines():
            if not context_re.search(line):
                continue
            r = parser(line)
            if r.ok:
                return p, r, line.strip()
    return None


def _validity_field(pages: dict[int, str], as_of: date) -> Field:
    hit = _first_section_or_line(parse_validity, pages, _VALIDITY_HEADING_RE,
                                 _VALIDITY_CONTEXT_RE)
    if hit is not None:
        p, r, quote = hit
        v = r.value
        value = v if isinstance(v, date) else add_duration(as_of, v)
        return Field(value, page=p, quote=quote)
    return _unresolved_field(parse_validity, pages, _VALIDITY_CONTEXT_RE)


def _payment_section(pages: dict[int, str]) -> tuple[int, str] | None:
    """Text of the PAYMENT section (heading line up to the next heading)."""
    for p, full, _ in _iter_sections(pages, _PAYMENT_HEADING_RE):
        return p, full
    return None


def _payment_field(pages: dict[int, str]) -> Field:
    section = _payment_section(pages)
    if section is not None:
        p, text = section
        r = parse_payment(text)
        if r.ok:
            quote = _line_quote(text, parse_payment)
            return Field(list(r.value), page=p, quote=quote)
        return _unresolved_field(parse_payment, {p: text}, _PAYMENT_LINE_RE,
                                gate=True)
    # No payment section heading: fall back to a whole-page scan.
    for p, r in ((p, parse_payment(t)) for p, t in sorted(pages.items())):
        if r.ok:
            quote = _line_quote(pages[p], parse_payment)
            return Field(list(r.value), page=p, quote=quote)
    return _unresolved_field(parse_payment, pages, _PAYMENT_LINE_RE, gate=True)


def _escalation_field(pages: dict[int, str]) -> Field:
    hit = _first_ok(parse_escalation, pages)
    if hit is not None:
        p, r = hit
        quote = _line_quote(pages[p], parse_escalation) or \
            _context_line(pages[p], re.compile(r"escalat\w*", re.I))
        return Field(r.value, page=p, quote=quote)
    return _unresolved_field(parse_escalation, pages,
                             re.compile(r"escalat\w*", re.I))


def _warranty_field(pages: dict[int, str]) -> Field:
    hit = _first_section_or_line(parse_warranty, pages, _WARRANTY_HEADING_RE,
                                 _WARRANTY_CONTEXT_RE)
    if hit is not None:
        p, r, quote = hit
        d = r.value
        if d.unit == "months":
            return Field(d.amount, page=p, quote=quote)
        if d.unit == "years":
            return Field(d.amount * 12, page=p, quote=quote)
        return Field(None, REASON_WARRANTY_UNIT, page=p, quote=quote)
    return _unresolved_field(parse_warranty, pages, _WARRANTY_CONTEXT_RE)


def _lead_time_field(pages: dict[int, str]) -> Field:
    hit = _first_section_or_line(parse_lead_time, pages, _LEAD_TIME_HEADING_RE,
                                 _LEAD_TIME_CONTEXT_RE)
    if hit is not None:
        p, r, quote = hit
        d = r.value
        if d.unit == "days":
            return Field(d.amount, page=p, quote=quote)
        if d.unit == "weeks":
            return Field(d.amount * 7, page=p, quote=quote)
        return Field(None, REASON_LEAD_TIME_UNIT, page=p, quote=quote)
    return _unresolved_field(parse_lead_time, pages, _LEAD_TIME_CONTEXT_RE)


def _partial_field(pages: dict[int, str]) -> Field:
    mentioned: tuple[int, str] | None = None
    for p, line in _page_lines(pages):
        if not _PARTIAL_RE.search(line):
            continue
        if _PARTIAL_NEG_RE.search(line):
            return Field(False, page=p, quote=line.strip())
        if _PARTIAL_POS_RE.search(line):
            return Field(True, page=p, quote=line.strip())
        if mentioned is None:
            mentioned = (p, line.strip())
    if mentioned is not None:
        return Field(None, REASON_AMBIGUOUS, mentioned[0], mentioned[1])
    return Field(None, REASON_NOT_STATED)


def _base_vs_options_field(table: PriceTable | None) -> Field:
    if table is None:
        return Field(None, REASON_NOT_FOUND)
    scope = BaseScope(table.subtotal, table.options)
    page = table.page
    quote = table.subtotal_quote or table.total_quote
    return Field(scope, page=page, quote=quote)


_DELIVERY_DATE_RE = re.compile(
    r"(?:site\s+delivery|delivery\s+(?:at\s+site|deadline|date|by|on)|deliver(?:y|ed)\s+(?:by|on|before))",
    re.IGNORECASE)
_DMY_RE = re.compile(r"(\d{1,2})[-/ ]([A-Za-z]{3,9})[-/ ,]*(\d{4})")


def _delivery_date_field(pages: dict[int, str], as_of: date) -> Field | None:
    """Lead time from a stated delivery DATE ("Site delivery by 15-Aug-2027"), in days from `as_of`.

    The date may sit on the line below its label (table cells). The quote is the label line
    plus the date line, so it still verifies against the page.
    """
    for p in sorted(pages):
        lines = [ln.strip() for ln in pages[p].splitlines() if ln.strip()]
        for i, line in enumerate(lines):
            if not _DELIVERY_DATE_RE.search(line) or re.search(r"drawing|ITP|submit", line, re.IGNORECASE):
                continue
            window = line if _first_date(line)[0] or _DMY_RE.search(line) else (line + " " + lines[i + 1] if i + 1 < len(lines) else line)
            when = _first_date(window)[0]
            if when is None:
                m = _DMY_RE.search(window)
                if m and m.group(2)[:3].lower() in _MONTHS:
                    try:
                        when = date(int(m.group(3)), _MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
                    except ValueError:
                        when = None
            if when is not None and when > as_of:
                return Field((when - as_of).days, page=p, quote=window)
    return None


def extract_commercial(doc_id: str, store, as_of: date) -> CommercialTerms:
    """Extract the commercial terms of one bid document (T115).

    ``store`` needs ``page_count(doc_id)`` and ``get_page(doc_id, page)``
    (see ``common.docstore.DocStore``). ``as_of`` is the reference date for
    validity arithmetic; pass it explicitly for deterministic results.

    Every field is a :class:`Field`: a value with its source page/quote, or
    ``None`` plus a stable reason. Nothing is ever defaulted to a favorable
    value: no price is invented, no currency assumed, no freight, warranty,
    or tax filled in.
    """
    n = store.page_count(doc_id)
    pages = {p: store.get_page(doc_id, p) for p in range(1, n + 1)}
    table = _parse_price_table(pages)
    incoterm_field, _ = _incoterm_field(pages)
    return CommercialTerms(
        doc_id=doc_id,
        as_of=as_of,
        price=_price_field(pages),
        currency=_currency_field(pages),
        incoterm=incoterm_field,
        freight=_freight_field(pages),
        taxes=_taxes_field(pages),
        validity_date=_validity_field(pages, as_of),
        payment_milestones=_payment_field(pages),
        escalation=_escalation_field(pages),
        warranty_months=_warranty_field(pages),
        lead_time_days=_delivery_date_field(pages, as_of) or _lead_time_field(pages),
        partial_shipment=_partial_field(pages),
        base_vs_options=_base_vs_options_field(table),
        price_table=table,
    )
