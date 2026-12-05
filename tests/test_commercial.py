"""Tests for agents/bid_leveler/commercial.py — commercial term and date
parsing (T114).

Covers valid, invalid, "TBD", "subject to", and leap/day-count cases,
plus the exact commercial lines used in the project_alpha / project_beta
bid sources, and proves the parsing helpers never consult the clock.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from agents.bid_leveler import commercial as C
from agents.bid_leveler.commercial import (
    Duration,
    PaymentTerm,
    add_duration,
    end_date,
    parse_date,
    parse_duration,
    parse_escalation,
    parse_incoterm,
    parse_lead_time,
    parse_payment,
    parse_validity,
    parse_warranty,
)


# --------------------------------------------------------------------------
# absolute dates: valid
# --------------------------------------------------------------------------

def test_parse_date_iso():
    assert C.parse_date("Delivery date: 2027-03-15 ARO.").value == date(2027, 3, 15)
    assert C.parse_date("2027-3-15").value == date(2027, 3, 15)


def test_parse_date_us_slash():
    assert C.parse_date("Valid through 03/15/2027.").value == date(2027, 3, 15)
    assert C.parse_date("03/5/2027").value == date(2027, 3, 5)


def test_parse_date_spoken_us():
    assert C.parse_date("March 15, 2027").value == date(2027, 3, 15)
    assert C.parse_date("The offer expires on March 15 2027.").value == date(2027, 3, 15)


def test_parse_date_first_in_text_wins():
    assert C.parse_date("2027-03-15 and 2027-04-01").value == date(2027, 3, 15)


# --------------------------------------------------------------------------
# absolute dates: invalid, missing year, absent
# --------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "2027-02-30",
    "Delivery: 13/45/2027",
    "March 32, 2027",
])
def test_parse_date_invalid_calendar(text):
    r = C.parse_date(text)
    assert r.value is None
    assert r.reason == C.REASON_INVALID_DATE


@pytest.mark.parametrize("text", ["12/25", "December 25"])
def test_parse_date_missing_year(text):
    r = C.parse_date(text)
    assert r.value is None
    assert r.reason == C.REASON_MISSING_YEAR


def test_parse_date_absent_and_empty():
    assert C.parse_date("no date in here").reason == C.REASON_NOT_FOUND
    assert C.parse_date("").reason == C.REASON_EMPTY
    assert C.parse_date("   ").reason == C.REASON_EMPTY


# --------------------------------------------------------------------------
# durations: valid (including the criterion phrases and bid wordings)
# --------------------------------------------------------------------------

def test_parse_duration_basic():
    assert C.parse_duration("30 days").value == Duration(30, "days")
    assert C.parse_duration("18 weeks").value == Duration(18, "weeks")
    assert C.parse_duration("12 months").value == Duration(12, "months")
    assert C.parse_duration("2 years").value == Duration(2, "years")


def test_parse_duration_word_and_parenthesized_numbers():
    assert C.parse_duration("thirty days").value == Duration(30, "days")
    assert C.parse_duration("thirty (30) days").value == Duration(30, "days")
    assert C.parse_duration("twelve (12) months").value == Duration(12, "months")
    assert C.parse_duration("twenty-four (24) months").value == Duration(24, "months")
    assert C.parse_duration("1 year").value == Duration(1, "years")


def test_parse_duration_qualifier_between_number_and_unit():
    assert C.parse_duration("thirty (30) calendar days").value == Duration(30, "days")


def test_parse_duration_nearby_date_does_not_leak_into_amount():
    assert C.parse_duration("by 2027-03-15 for 12 months").value == Duration(12, "months")


def test_parse_duration_invalid_and_absent():
    assert C.parse_duration("30").reason == C.REASON_NO_UNIT
    assert C.parse_duration("thirty").reason == C.REASON_NO_UNIT
    assert C.parse_duration("no period here").reason == C.REASON_NOT_FOUND
    assert C.parse_duration("").reason == C.REASON_EMPTY


def test_parse_duration_ambiguous():
    r = C.parse_duration("30 days or 30 months")
    assert r.value is None
    assert r.reason == C.REASON_AMBIGUOUS


# --------------------------------------------------------------------------
# validity
# --------------------------------------------------------------------------

def test_parse_validity_criterion_phrase():
    assert C.parse_validity("valid for 30 days").value == Duration(30, "days")


@pytest.mark.parametrize("text, expected", [
    ("This offer is valid for thirty (30) days from the date of submission.",
     Duration(30, "days")),
    ("This offer is valid for ninety (90) days from the date of submission.",
     Duration(90, "days")),
    ("This offer stands for forty-five (45) days from the date of this transmittal.",
     Duration(45, "days")),
    ("The quoted price is valid for sixty (60) days.",
     Duration(60, "days")),
    ("This offer is valid for thirty (30) calendar days from the date of submission.",
     Duration(30, "days")),
])
def test_parse_validity_bid_wordings(text, expected):
    assert C.parse_validity(text).value == expected


def test_parse_validity_until_date():
    r = C.parse_validity("valid until March 15, 2027")
    assert r.value == date(2027, 3, 15)


def test_parse_validity_date_and_period_is_ambiguous():
    r = C.parse_validity("valid for 30 days until March 15, 2027")
    assert r.value is None
    assert r.reason == C.REASON_AMBIGUOUS


def test_parse_validity_no_unit_and_absent():
    assert C.parse_validity("valid for 30").reason == C.REASON_NO_UNIT
    assert C.parse_validity("we ship fast").reason == C.REASON_NOT_FOUND


# --------------------------------------------------------------------------
# warranty
# --------------------------------------------------------------------------

def test_parse_warranty_criterion_phrase():
    assert C.parse_warranty("warranty 12 months").value == Duration(12, "months")


@pytest.mark.parametrize("text, expected", [
    ("Warranty: 12 months from date of delivery. We warrant the equipment.",
     Duration(12, "months")),
    ("Guarantee period: 18 months from acceptance at the site, covering defects.",
     Duration(18, "months")),
    ("Warranty period: twelve (12) months from acceptance at the site.",
     Duration(12, "months")),
    ("The lineup is warranted for twenty-four (24) months from startup, against defects.",
     Duration(24, "months")),
    ("Warranty: 24 months from date of delivery.",
     Duration(24, "months")),
])
def test_parse_warranty_bid_wordings(text, expected):
    assert C.parse_warranty(text).value == expected


def test_parse_warranty_or_alternative_is_ambiguous():
    r = C.parse_warranty(
        "Warranty period is 12 months from date of delivery or 18 months from "
        "date of shipment, whichever occurs first.")
    assert r.value is None
    assert r.reason == C.REASON_AMBIGUOUS


def test_parse_warranty_no_unit_and_absent():
    assert C.parse_warranty("warranty 12").reason == C.REASON_NO_UNIT
    assert C.parse_warranty("the equipment is new").reason == C.REASON_NOT_FOUND


# --------------------------------------------------------------------------
# lead time
# --------------------------------------------------------------------------

def test_parse_lead_time_criterion_phrase():
    assert C.parse_lead_time("lead time 18 weeks").value == Duration(18, "weeks")


@pytest.mark.parametrize("text, expected", [
    ("Delivery: 16 weeks ARO from order placement.", Duration(16, "weeks")),
    ("Estimated delivery date is 22 weeks from receipt of purchase order.",
     Duration(22, "weeks")),
    ("Delivery DDP to site. Estimated lead time 22 weeks from a confirmed order.",
     Duration(22, "weeks")),
    ("Delivery: 26 weeks ARO from order placement.", Duration(26, "weeks")),
])
def test_parse_lead_time_bid_wordings(text, expected):
    assert C.parse_lead_time(text).value == expected


def test_parse_lead_time_no_unit_and_absent():
    assert C.parse_lead_time("lead time 18").reason == C.REASON_NO_UNIT
    assert C.parse_lead_time("we are available").reason == C.REASON_NOT_FOUND


# --------------------------------------------------------------------------
# payment
# --------------------------------------------------------------------------

def test_parse_payment_criterion_phrase():
    r = C.parse_payment("60% with order")
    assert r.value == [PaymentTerm(60.0, "order")]


def test_parse_payment_milestones_bidb():
    r = C.parse_payment(
        "Payment terms are 60% due upon order confirmation, 30% due upon "
        "shipment, and 10% due upon delivery.")
    assert r.value == [
        PaymentTerm(60.0, "order"),
        PaymentTerm(30.0, "shipment"),
        PaymentTerm(10.0, "delivery"),
    ]


def test_parse_payment_advance_fat_delivery_net():
    r = C.parse_payment(
        "Payment: 50% advance on order confirmation, 40% on FAT, "
        "10% on delivery; all invoices net 15.")
    assert r.value == [
        PaymentTerm(50.0, "order"),
        PaymentTerm(40.0, "fat"),
        PaymentTerm(10.0, "delivery"),
        PaymentTerm(None, "net", 15),
    ]


def test_parse_payment_balance_net():
    r = C.parse_payment(
        "Payment: 20% due upon order confirmation, balance net 30 days from shipment.")
    assert r.value == [PaymentTerm(20.0, "order"), PaymentTerm(None, "net", 30)]


def test_parse_payment_net_only():
    r = C.parse_payment(
        "Payment terms are net 30 days from date of invoice. Milestone billing "
        "is available upon mutual agreement.")
    assert r.value == [PaymentTerm(None, "net", 30)]


def test_parse_payment_milestone_order_in_text_order():
    r = C.parse_payment(
        "Net 30 from invoice. Milestone billing available: 20% on order, "
        "40% on FAT, 25% on shipment, 15% on acceptance.")
    assert r.value == [
        PaymentTerm(None, "net", 30),
        PaymentTerm(20.0, "order"),
        PaymentTerm(40.0, "fat"),
        PaymentTerm(25.0, "shipment"),
        PaymentTerm(15.0, "acceptance"),
    ]


def test_parse_payment_invalid():
    assert C.parse_payment("60% discount").reason == C.REASON_NO_EVENT
    assert C.parse_payment("we accept checks").reason == C.REASON_NOT_FOUND
    assert C.parse_payment("").reason == C.REASON_EMPTY


# --------------------------------------------------------------------------
# escalation
# --------------------------------------------------------------------------

def test_parse_escalation_bid_wordings():
    assert C.parse_escalation("5% escalation").value == 5.0
    assert C.parse_escalation(
        "Prices are subject to a 5% escalation if raw material costs increase "
        "by more than 10% between the date of this proposal and the date of "
        "order placement.").value == 5.0
    assert C.parse_escalation(
        "Copper surcharge: an escalation of 5% applies to quoted prices after "
        "ninety (90) days from submission.").value == 5.0


def test_parse_escalation_invalid():
    assert C.parse_escalation("prices are firm").reason == C.REASON_NOT_FOUND
    assert C.parse_escalation("an escalation applies").reason == C.REASON_NO_PERCENT
    r = C.parse_escalation("an escalation of 5% applies, or a 3% escalation")
    assert r.value is None
    assert r.reason == C.REASON_AMBIGUOUS
    assert C.parse_escalation("").reason == C.REASON_EMPTY


# --------------------------------------------------------------------------
# incoterms
# --------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("Delivery is FOB factory. Buyer assumes all freight, insurance.", "FOB"),
    ("Delivery is DDP (Delivered Duty Paid) to the job site.", "DDP"),
    ("Delivery terms are FOB factory. Freight, rigging and", "FOB"),
])
def test_parse_incoterm_bid_wordings(text, expected):
    assert C.parse_incoterm(text).value == expected


def test_parse_incoterm_invalid():
    assert C.parse_incoterm("delivery to be discussed").reason == C.REASON_NOT_FOUND
    r = C.parse_incoterm("FOB factory or DDP to site")
    assert r.value is None
    assert r.reason == C.REASON_AMBIGUOUS


# --------------------------------------------------------------------------
# TBD / subject to / vague: None plus reason, never a guess
# --------------------------------------------------------------------------

@pytest.mark.parametrize("fn", [
    parse_duration,
    parse_validity,
    parse_warranty,
    parse_lead_time,
    parse_payment,
])
@pytest.mark.parametrize("text", [
    "TBD",
    "TBA",
    "to be determined",
    "to be confirmed",
    "Spare parts list and quantity TBD at this time.",
])
def test_tbd_returns_none_with_reason(fn, text):
    if fn is parse_duration:
        r = fn(text)
    else:
        # give the term-specific parsers their context word
        prefix = {
            parse_validity: "validity: ",
            parse_warranty: "warranty: ",
            parse_lead_time: "delivery: ",
            parse_payment: "payment: ",
        }[fn]
        r = fn(prefix + text)
    assert r.value is None
    assert r.reason == C.REASON_TBD


def test_tbd_does_not_guess_a_value():
    r = C.parse_warranty("warranty TBD")
    assert r.value is None and r.reason == C.REASON_TBD
    r = C.parse_validity("validity to be determined")
    assert r.value is None and r.reason == C.REASON_TBD


@pytest.mark.parametrize("fn, text", [
    (parse_lead_time,
     "Estimated delivery is subject to site conditions and is not guaranteed."),
    (parse_warranty, "warranty is subject to site acceptance"),
    (parse_validity, "validity subject to confirmation"),
])
def test_subject_to_returns_none_with_reason(fn, text):
    r = fn(text)
    assert r.value is None
    assert r.reason == C.REASON_SUBJECT_TO


@pytest.mark.parametrize("fn, text", [
    (parse_warranty,
     "Warranty applies as per our standard terms and conditions."),
    (parse_lead_time, "delivery as required"),
    (parse_duration, "duration as required"),
])
def test_vague_reference_returns_none_with_reason(fn, text):
    r = fn(text)
    assert r.value is None
    assert r.reason == C.REASON_VAGUE


# --------------------------------------------------------------------------
# date arithmetic: deterministic with as-of; leap and day-count cases
# --------------------------------------------------------------------------

def test_add_duration_months_leap_and_clamp():
    # leap year: end of January -> end of February
    assert add_duration(date(2024, 1, 31), Duration(1, "months")) == date(2024, 2, 29)
    # non-leap year: clamps to Feb 28
    assert add_duration(date(2023, 1, 31), Duration(1, "months")) == date(2023, 2, 28)
    # year boundary
    assert add_duration(date(2023, 12, 31), Duration(1, "months")) == date(2024, 1, 31)


def test_add_duration_years_leap_clamp():
    assert add_duration(date(2024, 2, 29), Duration(1, "years")) == date(2025, 2, 28)
    assert add_duration(date(2024, 2, 29), Duration(2, "years")) == date(2026, 2, 28)


def test_add_duration_days_crossing_february():
    # leap year: Jan 31 + 30 days crosses the 29-day February
    assert add_duration(date(2024, 1, 31), Duration(30, "days")) == date(2024, 3, 1)
    # non-leap: one day later
    assert add_duration(date(2023, 1, 31), Duration(30, "days")) == date(2023, 3, 2)
    assert add_duration(date(2024, 1, 15), Duration(30, "days")) == date(2024, 2, 14)


def test_add_duration_weeks():
    base = date(2027, 1, 1)
    assert add_duration(base, Duration(18, "weeks")) == base + timedelta(weeks=18)


def test_end_date_uses_supplied_as_of():
    assert end_date(Duration(30, "days"), as_of=date(2026, 12, 1)) == date(2026, 12, 31)
    assert end_date(Duration(1, "months"), as_of=date(2024, 1, 31)) == date(2024, 2, 29)
    assert end_date(Duration(12, "months"), as_of=date(2026, 12, 1)) == date(2027, 12, 1)


def test_as_of_date_passthrough():
    assert C.as_of_date(date(2026, 1, 1)) == date(2026, 1, 1)


# --------------------------------------------------------------------------
# purity: parsing helpers never call datetime.now()
# --------------------------------------------------------------------------

class _ClockError(Exception):
    pass


class _Clock:
    """Stand-in for the datetime class whose now() fails loudly."""

    @staticmethod
    def now(tz=None):
        raise _ClockError("datetime.now() called inside a parsing helper")


def test_parsers_never_consult_the_clock(monkeypatch):
    monkeypatch.setattr(C, "datetime", _Clock)
    # default path (as_of omitted) is where the clock is consulted
    with pytest.raises(_ClockError):
        C.as_of_date()
    with pytest.raises(_ClockError):
        end_date(Duration(30, "days"))
    # but every parsing helper and the as_of-supplied arithmetic never do
    assert C.parse_date("2027-03-15").value == date(2027, 3, 15)
    assert C.parse_validity("valid for 30 days").value == Duration(30, "days")
    assert C.parse_warranty("warranty 12 months").value == Duration(12, "months")
    assert C.parse_lead_time("lead time 18 weeks").value == Duration(18, "weeks")
    assert C.parse_payment("60% with order").value == [PaymentTerm(60.0, "order")]
    assert C.parse_escalation("5% escalation").value == 5.0
    assert C.parse_incoterm("Delivery is FOB factory.").value == "FOB"
    assert add_duration(date(2024, 1, 31), Duration(1, "months")) == date(2024, 2, 29)
    assert end_date(Duration(30, "days"), as_of=date(2026, 12, 1)) == date(2026, 12, 31)


def test_parsed_result_contract():
    ok = C.parse_duration("30 days")
    assert ok.ok and ok.reason == ""
    bad = C.parse_duration("TBD")
    assert not bad.ok and bad.reason == C.REASON_TBD


# --------------------------------------------------------------------------
# T115 — whole-document commercial extraction
# --------------------------------------------------------------------------

class _FakeStore:
    def __init__(self, pages: dict[int, str]) -> None:
        self._pages = pages

    def page_count(self, doc_id: str) -> int:
        return len(self._pages)

    def get_page(self, doc_id: str, page: int) -> str:
        return self._pages[page]


def _verify_all_ok_fields(terms: C.CommercialTerms, doc_id: str, store) -> None:
    from common.schemas import Evidence
    from common.verify import verify

    for name in (
        "price", "currency", "incoterm", "freight", "taxes",
        "validity_date", "payment_milestones", "escalation",
        "warranty_months", "lead_time_days", "partial_shipment",
        "base_vs_options",
    ):
        field = getattr(terms, name)
        if field.ok:
            assert field.page is not None, f"{name} missing page"
            assert field.quote, f"{name} missing quote"
            res = verify(Evidence(doc_id=doc_id, page=field.page, quote=field.quote), store)
            assert res.verified, f"{name} quote failed verify: {res}"


def test_extract_delivered_bid_pdf(tmp_path):
    from pathlib import Path
    from common.docstore import DocStore

    pdf = Path("data/project_alpha/bids/bidA.pdf")
    store = DocStore(tmp_path / "doc.db")
    store.ingest(pdf, doc_id="bidA")

    terms = C.extract_commercial("bidA", store, as_of=date(2026, 12, 1))
    assert terms.price.value == 1252680.0
    assert terms.currency.value == "USD"
    assert terms.incoterm.value == "DDP"
    assert terms.freight.value == "delivered"
    assert len(terms.taxes.value) == 1
    assert terms.taxes.value[0].amount == 84680.0
    assert terms.validity_date.value == date(2027, 3, 1)
    assert len(terms.payment_milestones.value) >= 4
    assert terms.escalation.value is None and terms.escalation.reason == C.REASON_NOT_FOUND
    assert terms.warranty_months.value == 12
    assert terms.lead_time_days.value == 112
    assert terms.partial_shipment.value is None and terms.partial_shipment.reason == C.REASON_NOT_STATED
    assert terms.base_vs_options.value.base_total == 1168000.0
    assert terms.base_vs_options.value.options == ()
    _verify_all_ok_fields(terms, "bidA", store)


def test_extract_fob_bid_pdf(tmp_path):
    from pathlib import Path
    from common.docstore import DocStore

    pdf = Path("data/project_alpha/bids/bidB.pdf")
    store = DocStore(tmp_path / "doc.db")
    store.ingest(pdf, doc_id="bidB")

    terms = C.extract_commercial("bidB", store, as_of=date(2026, 12, 1))
    assert terms.price.value == 1056413.0
    assert terms.currency.value == "USD"
    assert terms.incoterm.value == "FOB"
    assert terms.freight.value == "excluded"
    assert terms.validity_date.value == date(2026, 12, 31)
    assert terms.lead_time_days.value == 154
    assert terms.warranty_months.value is None
    assert terms.warranty_months.reason == C.REASON_AMBIGUOUS
    assert terms.base_vs_options.value.base_total == 985000.0
    _verify_all_ok_fields(terms, "bidB", store)


def test_extract_ambiguous_bid_pdf(tmp_path):
    from pathlib import Path
    from common.docstore import DocStore

    pdf = Path("data/project_alpha/bids/bid_ambiguous.pdf")
    store = DocStore(tmp_path / "doc.db")
    store.ingest(pdf, doc_id="bid_ambiguous")

    terms = C.extract_commercial("bid_ambiguous", store, as_of=date(2026, 12, 1))
    assert terms.price.value == 1265550.0
    assert terms.currency.value == "USD"
    assert terms.incoterm.value == "DDP"
    assert terms.lead_time_days.value is None and terms.lead_time_days.reason == C.REASON_SUBJECT_TO
    assert terms.warranty_months.value is None and terms.warranty_months.reason == C.REASON_VAGUE
    assert terms.base_vs_options.value.base_total == 1180000.0
    assert len(terms.base_vs_options.value.options) == 2
    assert all(opt.amount is None for opt in terms.base_vs_options.value.options)
    _verify_all_ok_fields(terms, "bid_ambiguous", store)


def test_extract_unit_price_table():
    store = _FakeStore({
        1: (
            "PRICE SCHEDULE\n"
            "All prices in USD.\n"
            "1.0   480V Feeder Breaker        4  EA   12,500   50,000\n"
            "2.0   Power Meter                2  EA    3,000    6,000\n"
            "Subtotal: 56,000\n"
            "OPTIONS\n"
            "3.0   Extended spares kit        1  LS    4,500    4,500\n"
            "TOTAL: 56,000\n"
        ),
    })
    terms = C.extract_commercial("unit_bid", store, as_of=date(2026, 12, 1))
    assert terms.price.value == 56000.0
    assert terms.price_table is not None
    assert len(terms.price_table.items) == 2
    assert terms.price_table.items[0].qty == 4
    assert terms.price_table.items[0].unit == "EA"
    assert terms.price_table.items[0].unit_price == 12500.0
    assert terms.price_table.items[0].amount == 50000.0
    assert terms.base_vs_options.value.base_total == 56000.0
    assert len(terms.base_vs_options.value.options) == 1
    assert terms.base_vs_options.value.options[0].amount == 4500.0


def test_extract_non_usd_currency():
    store = _FakeStore({
        1: (
            "PRICE SCHEDULE\n"
            "All prices in EUR.\n"
            "1.0   Main switchgear lineup     1  LS   400,000\n"
            "Subtotal: 400,000\n"
            "TOTAL: 400,000\n"
            "Taxes are not applicable.\n"
        ),
        2: (
            "1. DELIVERY\n"
            "Delivery is CIP to the project site. No partial shipments permitted.\n"
            "Estimated delivery: 10 weeks ARO.\n"
        ),
    })
    terms = C.extract_commercial("eur_bid", store, as_of=date(2026, 12, 1))
    assert terms.currency.value == "EUR"
    assert terms.currency.page == 1
    assert terms.incoterm.value == "CIP"
    assert terms.freight.value == "delivered"
    assert terms.taxes.value == []
    assert terms.partial_shipment.value is False
    assert terms.lead_time_days.value == 70


def test_extract_missing_price_and_missing_fields_are_null_with_reason():
    store = _FakeStore({
        1: "Letter of transmittal.\nWe are pleased to submit our technical proposal.\n",
    })
    terms = C.extract_commercial("empty_bid", store, as_of=date(2026, 12, 1))
    for name in (
        "price", "currency", "incoterm", "freight", "taxes",
        "validity_date", "payment_milestones", "escalation",
        "warranty_months", "lead_time_days", "partial_shipment",
        "base_vs_options",
    ):
        field = getattr(terms, name)
        assert field.value is None, f"{name} unexpectedly defaulted to {field.value!r}"
        assert field.reason, f"{name} missing reason"
    assert terms.price_table is None
