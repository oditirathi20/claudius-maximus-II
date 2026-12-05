"""Tests for agents/bid_leveler/redflags.py — deterministic red-flag rules
(T116) plus the LLM pass over exceptions and fine print (T117).
Cross-page contradiction detection: summary / price table / detail pages,
numeric normalization (units, thousands separators) and text
normalization (case/whitespace) are covered by the contradiction cases
(T118).

One positive and one negative case per rule family, all on an in-memory
page store (no I/O, no clock). The LLM section runs the pass against the
fake provider (set_fake): a paraphrased quote is dropped and counted, a
verbatim quote is kept, and the prompt carries only page text, checklist
row labels, and the finding schema. The real-data section runs the
deterministic rules over the actual project_alpha bid PDFs through
common.docstore and checks the planted traps (T1, T2, T6-T9, T11, T12 in
docs/scenarios_and_data.md) plus the no-false-positive bids.
"""
from __future__ import annotations

import re
import tempfile
from datetime import date, timedelta
from pathlib import Path

import pytest

from common import llm
from common.docstore import DocStore
from common.verify import verify
from common.schemas import Evidence, Finding

from agents.bid_leveler import redflags as RF
from agents.bid_leveler.redflags import (
    BidContext,
    LLMRedFlagCandidates,
    LLMRedFlagResult,
    make_finding,
    run_llm_red_flags,
    run_red_flags,
)


@pytest.fixture(autouse=True)
def fake_llm_env(tmp_path, monkeypatch):
    """Every test runs against the fake LLM provider (offline)."""
    monkeypatch.setenv("KAYA_LLM_PROVIDER", "fake")
    monkeypatch.setenv("KAYA_CACHE_DIR", str(tmp_path / "llm"))
    monkeypatch.setenv("KAYA_COSTS_PATH", str(tmp_path / "costs.jsonl"))
    llm.set_fake(None)
    yield
    llm.set_fake(None)

ROOT = Path(__file__).resolve().parents[1]
BIDS_DIR = ROOT / "data" / "project_alpha" / "bids"


class MemStore:
    """In-memory page store with the common.docstore read interface."""

    def __init__(self, pages: dict[int, str]):
        self.pages = dict(pages)

    def page_count(self, doc_id: str) -> int:
        return max(self.pages) if self.pages else 0

    def get_page(self, doc_id: str, page: int) -> str:
        if page not in self.pages:
            raise KeyError(f"{doc_id} page {page}")
        return self.pages[page]

    def search(self, doc_id: str, query: str):
        """common.docstore-shaped search: pages answering any query word."""
        terms = [t for t in re.split(r"[^a-z0-9]+", query.lower()) if len(t) > 1]
        hits = []
        for page in sorted(self.pages):
            text = " ".join(self.pages[page].lower().split())
            if any(t in text for t in terms):
                hits.append((page, text[:120]))
        return hits


def _fams(findings, family: str):
    return [f for f in findings if f.finding_id.startswith(f"rf-{family}-")]


# --------------------------------------------------------------------------
# family 1: hidden exclusions
# --------------------------------------------------------------------------

def test_hidden_exclusion_positive():
    store = MemStore({
        1: "On-site supervision and erection oversight are not included.",
        2: "Seismic qualification certificate is excluded from the base scope.",
        3: "Infrared inspection windows are available at additional cost.",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_HIDDEN)
    assert len(fam) == 3
    assert all(isinstance(f, Finding) for f in fam)
    assert all(f.type == "exclusion" and f.status == "verified" for f in fam)
    assert all(e.verified for f in fam for e in f.evidence)


def test_hidden_exclusion_negative():
    store = MemStore({
        1: "All items specified in Section 26 13 00 are included in the base price.",
        2: "Infrared inspection windows are included at no additional cost.",
    })
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_HIDDEN) == []


# --------------------------------------------------------------------------
# family 2: 'by others' / N.I.C. / allowance / TBD / 'subject to'
# --------------------------------------------------------------------------

def test_deferred_positive():
    store = MemStore({
        1: "Startup and commissioning by others.",
        2: "Spare parts allowance of $15,000.",
        3: "N.I.C. (no information contained)",
        4: "Spare parts list and quantity TBD at this time.",
        5: "Estimated delivery is subject to site conditions",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_DEFERRED)
    assert len(fam) == 5
    by_quote = {f.evidence[0].quote: f for f in fam}
    assert by_quote["Startup and commissioning by others."].type == "exclusion"
    assert by_quote["Spare parts allowance of $15,000."].type == "exclusion"
    assert by_quote["N.I.C. (no information contained)"].type == "risk"
    assert by_quote["Spare parts list and quantity TBD at this time."].type == "risk"
    assert by_quote["Estimated delivery is subject to site conditions"].type == "risk"
    assert all(f.status == "verified" for f in fam)


def test_deferred_negative():
    store = MemStore({1: "Startup and commissioning are included in the base price."})
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_DEFERRED) == []


# --------------------------------------------------------------------------
# family 3: freight FOB vs delivered
# --------------------------------------------------------------------------

def test_freight_positive():
    store = MemStore({1: "Delivery is FOB factory."})
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_FREIGHT)
    assert len(fam) == 1
    assert fam[0].type == "exclusion"
    assert fam[0].status == "verified"
    assert fam[0].evidence[0].quote == "Delivery is FOB factory."


def test_freight_negative_delivered():
    store = MemStore({1: "Delivery is DDP to the job site."})
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_FREIGHT) == []


# --------------------------------------------------------------------------
# family 4: validity shorter than the award window
# --------------------------------------------------------------------------

def test_validity_positive():
    store = MemStore({
        1: "This offer is valid for thirty (30) days from the date of submission.",
    })
    ctx = BidContext(order_date=date(2027, 1, 15), award_window_days=75)
    fam = _fams(run_red_flags(store, "bidX.pdf", ctx), RF.FAMILY_VALIDITY)
    assert len(fam) == 1
    assert fam[0].type == "risk"
    assert fam[0].status == "verified"
    # valid to 2027-02-14, award 2027-03-31 -> 45 days short
    assert fam[0].impact.schedule_days == 45


def test_validity_negative_long_enough():
    store = MemStore({
        1: "This offer is valid for ninety (90) days from the date of submission.",
    })
    ctx = BidContext(order_date=date(2027, 1, 15), award_window_days=75)
    assert _fams(run_red_flags(store, "bidX.pdf", ctx), RF.FAMILY_VALIDITY) == []


def test_validity_negative_no_context():
    store = MemStore({
        1: "This offer is valid for thirty (30) days from the date of submission.",
    })
    # No award window in the context: no comparison, no finding.
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_VALIDITY) == []


# --------------------------------------------------------------------------
# family 5: escalation / surcharge
# --------------------------------------------------------------------------

def test_escalation_positive():
    store = MemStore({
        1: "Prices are subject to a 5% escalation if raw material costs "
           "increase by more than 10%.",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_ESCALATION)
    assert len(fam) == 1
    assert fam[0].type == "risk"
    assert fam[0].status == "verified"
    assert "5%" in fam[0].summary


def test_escalation_negative():
    store = MemStore({1: "Prices are fixed for the duration of the contract."})
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_ESCALATION) == []


# --------------------------------------------------------------------------
# family 6: warranty shorter than spec
# --------------------------------------------------------------------------

def test_warranty_positive():
    store = MemStore({1: "Warranty: 12 months from date of delivery."})
    ctx = BidContext(spec_warranty_months=24)
    fam = _fams(run_red_flags(store, "bidX.pdf", ctx), RF.FAMILY_WARRANTY)
    assert len(fam) == 1
    assert fam[0].type == "deviation"
    assert fam[0].status == "verified"


def test_warranty_negative_meets_spec():
    store = MemStore({1: "Warranty period is 24 months from date of delivery."})
    ctx = BidContext(spec_warranty_months=24)
    assert _fams(run_red_flags(store, "bidX.pdf", ctx), RF.FAMILY_WARRANTY) == []


def test_warranty_negative_no_spec_requirement():
    store = MemStore({1: "Warranty: 12 months from date of delivery."})
    # No spec warranty in the context: nothing to compare, no finding.
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_WARRANTY) == []


# --------------------------------------------------------------------------
# family 7: lead time later than need-by, including testing
# --------------------------------------------------------------------------

def test_lead_time_positive_including_testing():
    store = MemStore({1: "Delivery: 16 weeks ARO from order placement."})
    ctx = BidContext(order_date=date(2027, 1, 18), need_by=date(2027, 3, 15),
                     test_days=14)
    fam = _fams(run_red_flags(store, "bidX.pdf", ctx), RF.FAMILY_LEAD_TIME)
    assert len(fam) == 1
    assert fam[0].type == "risk"
    assert fam[0].status == "verified"
    delivery = date(2027, 1, 18) + timedelta(days=16 * 7 + 14)
    assert fam[0].impact.schedule_days == (delivery - date(2027, 3, 15)).days


def test_lead_time_negative_in_time():
    store = MemStore({1: "Delivery: 4 weeks from order placement."})
    ctx = BidContext(order_date=date(2027, 1, 1), need_by=date(2027, 4, 1))
    assert _fams(run_red_flags(store, "bidX.pdf", ctx), RF.FAMILY_LEAD_TIME) == []


# --------------------------------------------------------------------------
# family 8: front-loaded payment
# --------------------------------------------------------------------------

def test_front_loaded_positive():
    store = MemStore({
        1: "Payment terms are 60% due upon order confirmation, "
           "30% due upon shipment, and 10% due upon delivery.",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_PAYMENT)
    assert len(fam) == 1
    assert fam[0].type == "risk"
    assert fam[0].status == "verified"
    assert "60%" in fam[0].summary


def test_front_loaded_negative_normal_milestones():
    store = MemStore({
        1: "Payment terms are net 30 days from date of invoice. Milestone "
           "billing is available upon mutual agreement: 10% on order",
        2: "confirmation, 50% on FAT witness, 30% on shipment, 10% on delivery.",
    })
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_PAYMENT) == []


# --------------------------------------------------------------------------
# family 9: cross-page contradiction
# --------------------------------------------------------------------------

def test_contradiction_positive_cross_page():
    store = MemStore({
        1: "Main bus continuous current rating: 4800 A",
        2: "Scope of work follows on the next pages.",
        3: "Main bus continuous current rating: 4000 A",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION)
    assert len(fam) == 1
    assert fam[0].type == "conflict"
    assert fam[0].status == "verified"
    assert sorted(e.page for e in fam[0].evidence) == [1, 3]
    assert all(e.verified for e in fam[0].evidence)


def test_contradiction_positive_total():
    store = MemStore({1: "TOTAL: 1,252,680", 2: "TOTAL: 1,250,680"})
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION)
    assert len(fam) == 1
    assert fam[0].type == "conflict"


def test_contradiction_negative_consistent():
    store = MemStore({
        1: "Main bus continuous current rating: 4000 A",
        2: "Main bus continuous current rating: 4000 A",
        3: "Main bus continuous current rating: 4,000 A",
    })
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION) == []


def test_contradiction_numeric_real_unit_mismatch():
    """A real numeric contradiction found through unit normalization:
    4.8 kA (4800 A) on one page, 4000 A on another — 4800 != 4000."""
    store = MemStore({
        1: "SUMMARY\nMain bus continuous current rating: 4.8 kA",
        2: "Scope of work follows on the next pages.",
        3: "Main bus continuous current rating: 4000 A",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION)
    assert len(fam) == 1
    f = fam[0]
    assert f.type == "conflict"
    assert f.status == "verified"
    assert sorted(e.page for e in f.evidence) == [1, 3]
    assert all(e.verified for e in f.evidence)
    assert "bus_rating_a" in f.summary


def test_contradiction_units_compatible_restatement():
    # 4.8 kA == 4800 A == "4,800 A": units and thousands separators are
    # normalized away, so the restatement is compatible, not a conflict.
    store = MemStore({
        1: "SUMMARY\nMain bus continuous current rating: 4.8 kA",
        2: "Main bus continuous current rating: 4800 A",
        3: "Main bus continuous current rating: 4,800 A",
    })
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION) == []


def test_contradiction_warranty_years_months_compatible():
    store = MemStore({
        1: "WARRANTY\nWarranty: 1 year from date of delivery.",
        2: "Warranty: 12 months from date of delivery.",
    })
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION) == []


def test_contradiction_warranty_years_months_conflict():
    store = MemStore({
        1: "WARRANTY\nWarranty: 1 year from date of delivery.",
        2: "Warranty: 18 months from date of delivery.",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION)
    assert len(fam) == 1
    assert fam[0].type == "conflict"
    assert fam[0].status == "verified"


def test_contradiction_lead_time_weeks_days_compatible():
    store = MemStore({
        1: "SUMMARY\nDelivery: 16 weeks ARO from order placement.",
        2: "Lead time: 112 days from order.",
    })
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION) == []


def test_contradiction_lead_time_weeks_days_conflict():
    store = MemStore({
        1: "SUMMARY\nDelivery: 16 weeks ARO from order placement.",
        2: "Lead time: 120 days from order.",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION)
    assert len(fam) == 1
    assert fam[0].status == "verified"
    assert sorted(e.page for e in fam[0].evidence) == [1, 2]


def test_contradiction_text_case_whitespace_compatible():
    # "DDP" vs " ddp  " — case/whitespace only: a compatible restatement.
    store = MemStore({
        1: "SUMMARY\nDelivery is DDP to the job site.",
        2: "delivery:  ddp to the job site.",
    })
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION) == []


def test_contradiction_text_incoterm_conflict():
    store = MemStore({
        1: "SUMMARY\nDelivery is DDP to the job site.",
        2: "Delivery is FOB factory.",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION)
    assert len(fam) == 1
    f = fam[0]
    assert f.type == "conflict"
    assert f.status == "verified"
    assert sorted(e.page for e in f.evidence) == [1, 2]
    assert all(e.verified for e in f.evidence)


def test_contradiction_currency_case_compatible():
    store = MemStore({
        1: "SUMMARY\nAll prices in USD.",
        2: "currency: usd",
    })
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION) == []


def test_contradiction_currency_conflict():
    store = MemStore({
        1: "SUMMARY\nAll prices in USD.",
        2: "All amounts in EUR.",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION)
    assert len(fam) == 1
    assert fam[0].status == "verified"


def test_contradiction_across_summary_price_table_and_detail():
    # Summary, price table, and detail pages are all in scope: the bus
    # rating conflicts between summary and price table (the detail page
    # restates the summary), the short-circuit rating between price table
    # and detail. Each distinct value is quoted and both quotes verify.
    store = MemStore({
        1: "BID SUMMARY\nMain bus continuous current rating: 4800 A",
        2: "PRICE SCHEDULE\n"
           "1.0  Lineup (4000 A bus)  1  LS  680,000\n"
           "    Short-circuit current rating: 65 kA\n"
           "                             Subtotal:     1,168,000\n"
           "                     TOTAL:       1,252,680",
        3: "SCOPE OF WORK\n"
           "Main bus continuous current rating: 4800 A\n"
           "Short-circuit current rating: 63 kA",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION)
    assert len(fam) == 2
    by_key = {}
    for f in fam:
        if "bus_rating_a" in f.summary:
            by_key["bus"] = f
        elif "short_circuit_kA" in f.summary:
            by_key["sc"] = f
    assert set(by_key) == {"bus", "sc"}
    # summary vs price table (first occurrence of each value)
    assert sorted(e.page for e in by_key["bus"].evidence) == [1, 2]
    # price table vs detail
    assert sorted(e.page for e in by_key["sc"].evidence) == [2, 3]
    for f in fam:
        assert f.status == "verified"
        assert all(e.verified for e in f.evidence)
    assert "summary" in by_key["bus"].summary
    assert "price table" in by_key["bus"].summary
    assert "detail" in by_key["sc"].summary


def test_contradiction_same_page_is_not_cross_page():
    # Two different values on one page only: not a summary/price-table/
    # detail contradiction for this rule.
    store = MemStore({1: "TOTAL: 1,252,680\nTOTAL: 1,250,680"})
    assert _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION) == []


def test_contradiction_one_sided_quote_is_unverified():
    # Both sides of the contradiction must verify for the conflict to be
    # asserted; with only one side verified the Finding is
    # unverified/needs_human, never verified.
    store = MemStore({
        1: "SUMMARY\nMain bus continuous current rating: 4800 A",
        2: "Main bus continuous current rating: 4000 A",
    })
    fam = _fams(run_red_flags(store, "bidX.pdf"), RF.FAMILY_CONTRADICTION)
    assert len(fam) == 1
    assert fam[0].status == "verified"
    # the same conflict with the second-side quote missing from the page:
    # one side verifies, the other does not
    f = RF.make_finding(
        store, "bidX.pdf", RF.FAMILY_CONTRADICTION, "conflict",
        "Contradiction: bus_rating_a stated as 4800 A (page 1), "
        "4000 A (page 2)",
        [(1, "Main bus continuous current rating: 4800 A"),
         (2, "Main bus continuous current rating: 5000 A")],
    )
    assert f.type == "conflict"
    assert f.status in ("unverified", "needs_human")
    assert f.confidence < 0.6
    assert sorted(e.page for e in f.evidence if e.verified) == [1]


def test_normalize_number_units_and_separators():
    # thousands separators are dropped...
    assert RF.normalize_number("1,252,680") == 1252680.0
    assert RF.normalize_number("4,800") == 4800.0
    # ...and unit factors land values on the attribute's base unit
    assert RF.normalize_number("4.8", 1000.0) == 4800.0   # kA -> A
    assert RF.normalize_number("16", 7.0) == 112.0        # weeks -> days
    assert RF.normalize_number("1", 12.0) == 12.0         # years -> months


def test_normalize_text_case_whitespace():
    assert RF.normalize_text("  DDP  ") == "ddp"
    assert RF.normalize_text("FOB") == RF.normalize_text("fob")
    assert RF.normalize_text("a  b\tc") == "a b c"


def test_page_role_heading_driven():
    assert RF.page_role("BID SUMMARY\nMain bus: 4800 A") == "summary"
    assert RF.page_role("1. SUMMARY\nMain bus: 4800 A") == "summary"
    assert RF.page_role("PRICE SCHEDULE\nTOTAL: 1,252,680") == "price table"
    assert RF.page_role("TOTAL: 1,252,680") == "price table"
    assert RF.page_role("SCOPE OF WORK\nMain bus: 4000 A") == "detail"


# --------------------------------------------------------------------------
# cross-cutting contracts
# --------------------------------------------------------------------------

def test_findings_are_findings_not_strings():
    store = MemStore({
        1: "Startup and commissioning by others.",
        2: "Delivery is FOB factory.",
        3: "Warranty: 12 months from date of delivery.",
        4: "Payment terms are 60% due upon order confirmation, 30% due upon "
           "shipment, and 10% due upon delivery.",
    })
    ctx = BidContext(spec_warranty_months=24)
    findings = run_red_flags(store, "bidX.pdf", ctx)
    assert findings
    for f in findings:
        assert isinstance(f, Finding)
        assert f.status in ("verified", "unverified", "needs_human")
        assert f.evidence
        for e in f.evidence:
            assert isinstance(e, Evidence)
            assert isinstance(e.quote, str) and e.quote


def test_no_finding_without_evidence():
    store = MemStore({
        1: "A clean bid with a complete scope and no exclusions.",
        2: "Delivery is DDP to the job site.",
    })
    assert run_red_flags(store, "bidX.pdf") == []


def test_unverified_status_when_quote_fails():
    store = MemStore({1: "Delivery is FOB factory."})
    f = make_finding(store, "bidX.pdf", RF.FAMILY_FREIGHT, "exclusion",
                    "Freight not included in price",
                    [(1, "a quote that is not on the page")])
    assert f.status == "unverified"
    assert f.confidence < 0.6
    assert all(not e.verified for e in f.evidence)


def test_verified_status_when_quote_presents():
    store = MemStore({1: "Delivery is FOB factory."})
    f = make_finding(store, "bidX.pdf", RF.FAMILY_FREIGHT, "exclusion",
                    "Freight not included in price",
                    [(1, "Delivery is FOB factory.")])
    assert f.status == "verified"
    assert all(e.verified for e in f.evidence)


def test_deterministic_pass_never_calls_the_llm():
    # run_red_flags without use_llm must not touch the model at all.
    def handler(prompt, schema):
        raise AssertionError("deterministic pass must not call the model")
    llm.set_fake(handler)
    store = MemStore({
        1: "Startup and commissioning by others.",
        2: "Delivery is FOB factory.",
    })
    findings = run_red_flags(store, "bidX.pdf")
    assert findings
    assert all(f.status == "verified" for f in findings)


# --------------------------------------------------------------------------
# LLM pass over exceptions / fine print (T117)
# --------------------------------------------------------------------------

_FINE_PRINT_PAGE = (
    "Clarifications and exceptions\n"
    "1. On-site supervision by others.\n"
    "2. Infrared inspection windows are available at additional cost."
)


def _store_with_fine_print():
    return MemStore({
        1: "We are pleased to submit our bid for the package.",
        2: _FINE_PRINT_PAGE,
    })


def test_llm_pass_paraphrase_rejected_verbatim_kept():
    """set_fake proves: verbatim quote kept, paraphrased quote dropped."""
    store = _store_with_fine_print()
    captured: dict = {}

    def handler(prompt, schema):
        captured["schema"] = schema
        return {"candidates": [
            {"quote": "On-site supervision by others.", "page": 2,
             "type": "exclusion", "summary": "Supervision left to others",
             "confidence": 0.9},
            {"quote": "The vendor says infrared inspection is not covered "
                     "unless you pay extra.",
             "page": 2, "type": "exclusion",
             "summary": "paraphrase of the windows line", "confidence": 0.9},
        ]}

    llm.set_fake(handler)
    result = run_llm_red_flags(store, "bidX.pdf", job_id="job-001",
                               row_labels=["Startup and commissioning"])
    assert isinstance(result, LLMRedFlagResult)
    # the verbatim quote is kept and verified...
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.status == "verified"
    assert finding.evidence[0].quote == "On-site supervision by others."
    assert finding.evidence[0].page == 2
    assert finding.evidence[0].verified
    assert verify(finding.evidence[0], store).verified
    # ...the paraphrase is dropped and counted, never shown as verified
    assert result.dropped_unverified == 1
    for f in result.findings:
        for e in f.evidence:
            assert "unless you pay extra" not in e.quote
            assert e.verified
    assert captured["schema"] is LLMRedFlagCandidates


def test_llm_pass_prompt_is_only_pages_labels_and_schema():
    store = _store_with_fine_print()
    captured: dict = {}

    def handler(prompt, schema):
        captured["prompt"] = prompt
        captured["schema"] = schema
        return {"candidates": []}

    llm.set_fake(handler)
    run_llm_red_flags(store, "bidX.pdf", job_id="job-001",
                      row_labels=["Startup and commissioning", "Spare parts"])
    prompt = captured["prompt"]
    # the page the search selected and the checklist row labels are present...
    assert _FINE_PRINT_PAGE in prompt
    assert "[page 2]" in prompt
    assert "Startup and commissioning" in prompt
    assert "Spare parts" in prompt
    # ...and a page the search did not answer is not in the prompt
    assert "[page 1]" not in prompt
    assert "We are pleased to submit our bid for the package." not in prompt
    # ...the finding schema is what the model answers with...
    assert captured["schema"] is LLMRedFlagCandidates
    # ...and no project name, answer, or expected flag leaks into it
    assert "job-001" not in prompt
    assert "project_alpha" not in prompt
    assert "planted" not in prompt.lower()
    assert "trap" not in prompt.lower()


def test_llm_pass_search_fallback_reads_every_page():
    # No page answers the clarifications/exceptions/assumptions/terms
    # query: the pass falls back to every non-empty page.
    store = MemStore({
        1: "We are pleased to bid.",
        2: "Delivery is expected next spring.",
    })

    def handler(prompt, schema):
        return {"candidates": [
            {"quote": "Delivery is expected next spring.", "page": 2,
             "type": "risk", "summary": "Uncommitted delivery", "confidence": 0.7},
        ]}

    llm.set_fake(handler)
    result = run_llm_red_flags(store, "bidX.pdf")
    assert result.pages_considered == [1, 2]
    assert len(result.findings) == 1
    assert result.findings[0].evidence[0].quote == "Delivery is expected next spring."
    assert result.dropped_unverified == 0


def test_llm_pass_off_page_and_empty_quotes_dropped():
    store = _store_with_fine_print()

    def handler(prompt, schema):
        return {"candidates": [
            {"quote": "On-site supervision by others.", "page": 7,
             "type": "exclusion", "summary": "wrong page", "confidence": 0.9},
            {"quote": "   ", "page": 2,
             "type": "exclusion", "summary": "empty quote", "confidence": 0.9},
        ]}

    llm.set_fake(handler)
    result = run_llm_red_flags(store, "bidX.pdf")
    assert result.findings == []
    assert result.dropped_unverified == 2


def test_llm_pass_verified_quote_low_confidence_needs_human():
    store = _store_with_fine_print()

    def handler(prompt, schema):
        return {"candidates": [
            {"quote": "On-site supervision by others.", "page": 2,
             "type": "exclusion", "summary": "low confidence", "confidence": 0.2},
        ]}

    llm.set_fake(handler)
    result = run_llm_red_flags(store, "bidX.pdf")
    assert len(result.findings) == 1
    # quote verifies, but the model score is below the abstention threshold
    assert result.findings[0].status == "needs_human"
    assert result.findings[0].confidence < 0.6
    assert result.findings[0].evidence[0].verified


def test_run_red_flags_llm_pass_contributes_new_finding():
    store = MemStore({
        1: "Cover letter.",
        2: "Clarifications and exceptions\n"
           "1. On-site supervision by others.\n"
           "2. Cracking of the busbar during transport is the vendor's "
           "responsibility.",
    })

    def handler(prompt, schema):
        return {"candidates": [
            {"quote": "Cracking of the busbar during transport is the "
                     "vendor's responsibility.", "page": 2,
             "type": "risk", "summary": "Transport damage risk",
             "confidence": 0.8},
        ]}

    llm.set_fake(handler)
    findings = run_red_flags(store, "bidX.pdf", use_llm=True,
                             row_labels=["Startup and commissioning"])
    # one deterministic hit ('by others') + one LLM finding
    assert len(findings) == 2
    llm_findings = [f for f in findings if f.finding_id.startswith("rf-llm-")]
    assert len(llm_findings) == 1
    assert llm_findings[0].status == "verified"
    assert llm_findings[0].evidence[0].verified


def test_run_red_flags_llm_pass_dedupes_rule_hits():
    store = _store_with_fine_print()

    def handler(prompt, schema):
        return {"candidates": [
            {"quote": "On-site supervision by others.", "page": 2,
             "type": "exclusion", "summary": "duplicate of the rule hit",
             "confidence": 0.9},
            {"quote": "Infrared inspection windows are available at "
                     "additional cost.", "page": 2,
             "type": "exclusion", "summary": "also a rule hit",
             "confidence": 0.9},
        ]}

    llm.set_fake(handler)
    findings = run_red_flags(store, "bidX.pdf", use_llm=True)
    # both lines already fire deterministic rules: no LLM duplicates
    assert len(findings) == 2
    assert all(not f.finding_id.startswith("rf-llm-") for f in findings)


# --------------------------------------------------------------------------
# real data: project_alpha bid PDFs (traps T1, T2, T6-T9, T11, T12)
# --------------------------------------------------------------------------

def _s1_ctx() -> BidContext:
    # S1: goal "award ... by 2027-03-15"; bids submitted mid-Jan 2027;
    # spec requires warranty >= 24 months.
    return BidContext(
        order_date=date(2027, 1, 15),
        need_by=date(2027, 3, 15),
        award_by=date(2027, 3, 15),
        spec_warranty_months=24,
    )


@pytest.fixture(scope="module")
def real_store():
    if not (BIDS_DIR / "bidA.pdf").exists():
        pytest.skip("project_alpha bid PDFs not built")
    tmp = Path(tempfile.mkdtemp())
    store = DocStore(str(tmp / "t116_redflags.db"))
    for name in ("bidA.pdf", "bidB.pdf", "bidC.pdf"):
        store.ingest(str(BIDS_DIR / name))
    yield store
    store.close()
    for f in tmp.iterdir():
        f.unlink()


def test_real_bidb_planted_flags(real_store):
    findings = run_red_flags(real_store, "bidB.pdf", _s1_ctx())
    fams = _fams
    assert fams(findings, RF.FAMILY_DEFERRED)      # T1 "by others"
    assert fams(findings, RF.FAMILY_FREIGHT)       # T2 FOB factory
    assert fams(findings, RF.FAMILY_VALIDITY)      # T6 30-day validity
    assert fams(findings, RF.FAMILY_PAYMENT)       # T11 60% at order
    assert fams(findings, RF.FAMILY_HIDDEN)        # "not included" lines


def test_real_bida_planted_flags_and_clean_terms(real_store):
    findings = run_red_flags(real_store, "bidA.pdf", _s1_ctx())
    assert _fams(findings, RF.FAMILY_LEAD_TIME)    # T7 16 weeks
    assert _fams(findings, RF.FAMILY_WARRANTY)    # T8 12 < 24 months
    assert _fams(findings, RF.FAMILY_FREIGHT) == []          # DDP delivered
    assert _fams(findings, RF.FAMILY_PAYMENT) == []          # 10% at order
    assert _fams(findings, RF.FAMILY_ESCALATION) == []       # no escalation
    assert _fams(findings, RF.FAMILY_CONTRADICTION) == []


def test_real_bidc_planted_flags(real_store):
    findings = run_red_flags(real_store, "bidC.pdf", _s1_ctx())
    assert _fams(findings, RF.FAMILY_DEFERRED)     # T9 allowance wording
    assert _fams(findings, RF.FAMILY_ESCALATION)   # T12 5% escalation
    assert _fams(findings, RF.FAMILY_WARRANTY) == []    # 24 = spec
    assert _fams(findings, RF.FAMILY_CONTRADICTION) == []


def test_real_findings_all_verified_quotes(real_store):
    ctx = _s1_ctx()
    for doc in ("bidA.pdf", "bidB.pdf", "bidC.pdf"):
        findings = run_red_flags(real_store, doc, ctx)
        assert findings
        for f in findings:
            assert f.status == "verified"
            for e in f.evidence:
                assert e.verified
                assert verify(e, real_store).verified


def _trap_matched(findings: list[Finding], trap: dict, store: DocStore) -> bool:
    """Return True if at least one verified Finding matches trap doc/page/quote."""
    want_doc = trap["doc"]
    want_page = trap["page"]
    want_quote = " ".join(trap["quote"].lower().split())
    for f in findings:
        if f.status != "verified":
            continue
        for e in f.evidence:
            if not e.verified or e.doc_id != want_doc or e.page != want_page:
                continue
            if not verify(e, store).verified:
                continue
            got_quote = " ".join(e.quote.lower().split())
            if want_quote in got_quote or got_quote in want_quote:
                return True
    return False


@pytest.mark.parametrize("scenario_id,docs", [
    ("S1", ("bidA.pdf", "bidB.pdf", "bidC.pdf")),
    ("S9", ("bidA.pdf", "bidB.pdf", "bidC.pdf", "bidD.pdf", "bidE.pdf")),
])
def test_planted_trap_recall_s1_and_s9(scenario_id, docs, tmp_path):
    """T120: prove 100% recall with verified doc/page/quote on S1 and S9."""
    import json

    key_path = ROOT / "data" / "project_alpha" / "answer_key.json"
    if not key_path.exists() or not all((BIDS_DIR / d).exists() for d in docs):
        pytest.skip("project_alpha answer_key or bid PDFs not present")

    key = json.loads(key_path.read_text(encoding="utf-8"))
    traps = key["scenarios"][scenario_id]["traps"]

    store = DocStore(str(tmp_path / f"recall_{scenario_id}.db"))
    try:
        for d in docs:
            store.ingest(str(BIDS_DIR / d))
        ctx = _s1_ctx()
        by_doc = {d: run_red_flags(store, d, ctx) for d in docs}

        missed = []
        for trap in traps:
            hit = _trap_matched(by_doc[trap["doc"]], trap, store)
            print(f"[{scenario_id}] {trap['id']} ({trap['doc']} p{trap['page']}): {'HIT' if hit else 'MISS'}")
            if not hit:
                missed.append(trap["id"])

        recall = (len(traps) - len(missed)) / len(traps)
        print(f"[{scenario_id}] recall={recall:.2%} ({len(traps) - len(missed)}/{len(traps)})")

        # Negative control: clean attributes on bidA must produce no findings for those rules.
        assert _fams(by_doc["bidA.pdf"], RF.FAMILY_FREIGHT) == []
        assert _fams(by_doc["bidA.pdf"], RF.FAMILY_PAYMENT) == []
        assert _fams(by_doc["bidA.pdf"], RF.FAMILY_ESCALATION) == []

        assert not missed, f"{scenario_id} missed traps: {missed}"
    finally:
        store.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
