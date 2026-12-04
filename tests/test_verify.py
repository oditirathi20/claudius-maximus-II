"""Adversarial tests for the evidence verifier (testing priority #1).
See docs/shared_infrastructure.md §3.
"""
import pytest

from common.schemas import Evidence, Finding
from common.verify import verify, verify_finding


class Pages:
    def __init__(self, docs):
        self.docs = docs

    def get_page(self, doc_id, page):
        return self.docs[(doc_id, page)]


STORE = Pages(
    {
        ("a.pdf", 1): "Startup and commis-\nsioning by others.\nRated power: 1500 kW, 2.5 kA.",
        ("a.pdf", 2): "The vendor’s “standard” warranty – 12   months.\nsingle-\nphase unit",
        ("b.pdf", 1): "Freight is FOB factory.",
    }
)


def ev(quote, doc="a.pdf", page=1):
    return Evidence(doc_id=doc, page=page, quote=quote)


def test_exact_match() -> None:
    result = verify(ev("Rated power: 1500 kW"), STORE)
    assert result.verified and not result.fuzzy
    start, end = result.span
    assert STORE.get_page("a.pdf", 1)[start:end] == "Rated power: 1500 kW"


def test_line_break_hyphenation() -> None:
    assert verify(ev("Startup and commissioning by others."), STORE).verified
    assert verify(ev("single-phase unit", page=2), STORE).verified


def test_smart_quotes() -> None:
    assert verify(ev("The vendor's \"standard\" warranty - 12 months.", page=2), STORE).verified


def test_wrong_page_fails() -> None:
    assert not verify(ev("Startup and commissioning", page=2), STORE).verified
    assert not verify(ev("Startup and commissioning", page=99), STORE).verified


def test_paraphrase_fails() -> None:
    assert not verify(ev("Commissioning is done by others"), STORE).verified


@pytest.mark.parametrize("quote", ["", "   ", "a"])
def test_empty_quote_fails(quote) -> None:
    assert not verify(ev(quote), STORE).verified


def test_other_document_fails() -> None:
    assert not verify(ev("Freight is FOB factory."), STORE).verified
    assert not verify(ev("Freight is FOB factory.", doc="zzz.pdf"), STORE).verified


@pytest.mark.parametrize("quote", ["500 kW", "5 kA", "1500 k", "power: 1500 kW, 2"])
def test_partial_number_or_word_fails(quote) -> None:
    assert not verify(ev(quote), STORE).verified


def test_verify_finding_downgrades_on_any_bad_quote() -> None:
    f = Finding(
        finding_id="bl-0001", type="exclusion", summary="s", status="verified",
        confidence=0.9, evidence=[ev("by others"), ev("invented clause 9.9")],
    )
    checked = verify_finding(f, STORE)
    assert checked.status == "unverified"
    assert [e.verified for e in checked.evidence] == [True, False]
    assert verify_finding(f.model_copy(update={"evidence": []}), STORE).status == "unverified"
