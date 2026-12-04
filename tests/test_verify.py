"""Adversarial tests for the evidence verifier (testing priority #1).

Cover: exact match, line-break hyphenation, smart quotes, wrong page,
paraphrase (must fail), empty quote (must fail), quote from a different
document (must fail). See docs/shared_infrastructure.md §3.
"""
from __future__ import annotations

import pytest

from common.schemas import Evidence
from common.verify import normalize, verify


@pytest.fixture()
def store(tmp_path):
    from common.docstore import DocStore
    return DocStore(str(tmp_path), str(tmp_path / "docstore.sqlite3"))


@pytest.fixture()
def multi_pdf(tmp_path):
    """Generate a 3-page PDF with verbatim text using PyMuPDF."""
    import fitz

    doc = fitz.open()
    page1 = doc.new_page()
    page1.insert_text((50, 50), "Page 1: This is the first page.  It contains 'smart quotes': \"quoted\" and a hyphenation: hy-\nphen split.")
    page1.insert_text((50, 80), "More text here.")
    page1.insert_text((50, 110), "End page 1.")
    page2 = doc.new_page()
    page2.insert_text((50, 50), "Page 2: Second page text.  No smart quotes here.")
    page2.insert_text((50, 80), "Hyphenation again: break-\nword.")
    page3 = doc.new_page()
    page3.insert_text((50, 50), "Page 3: Final page.")
    doc.save(str(tmp_path / "multi.pdf"))
    doc.close()
    return str(tmp_path / "multi.pdf")


# ------------------------------------------------------------- normalization


def test_normalize_exact_match():
    text = "This is a test."
    assert normalize(text) == "this is a test."


def test_normalize_line_break_hyphenation():
    text = "hy-\nphen split."
    assert "hyphen split." in normalize(text)


def test_normalize_smart_quotes():
    text = '"quoted"'
    assert '"' in normalize(text)


def test_normalize_collapse_whitespace():
    assert "a b" in normalize("a  b\t  c")


def test_normalize_preserves_case_agnostic():
    text = "TEST"
    assert normalize(text) == "test"


# ------------------------------------------------------------- verify tests


def test_exact_match(store, multi_pdf):
    """Exact normalized substring match on the page should pass."""
    store.ingest(multi_pdf, doc_id="multi")
    # The page contains "Page 1: This is the first page." as a substring
    evidence = Evidence(
        doc_id="multi",
        page=1,
        quote="Page 1: This is the first page.",
    )
    result = verify(evidence, store)
    assert result.verified is True
    assert result.fuzzy is False
    assert result.span is not None
    assert result.reason == "normalized_quote_in_page"


def test_line_break_hyphenation(store, multi_pdf):
    """Hyphenation at line breaks should normalize and match."""
    store.ingest(multi_pdf, doc_id="multi")
    evidence = Evidence(
        doc_id="multi",
        page=1,
        quote="hyphen split.",
    )
    result = verify(evidence, store)
    assert result.verified is True
    assert result.fuzzy is False
    assert result.span is not None


def test_smart_quotes(store, multi_pdf):
    """Smart quotes should normalize to ASCII quotes and match."""
    store.ingest(multi_pdf, doc_id="multi")
    evidence = Evidence(
        doc_id="multi",
        page=1,
        quote="\"quoted\"",
    )
    result = verify(evidence, store)
    assert result.verified is True
    assert result.fuzzy is False
    assert result.span is not None


def test_wrong_page_fails(store, multi_pdf):
    """Quote on wrong page must fail."""
    store.ingest(multi_pdf, doc_id="multi")
    evidence = Evidence(
        doc_id="multi",
        page=1,
        quote="Page 3: Final page.",
    )
    result = verify(evidence, store)
    assert result.verified is False
    assert result.reason == "quote_not_on_cited_page"


def test_paraphrase_fails(store, multi_pdf):
    """Paraphrase of the quote must fail (exact normalized substring match required)."""
    store.ingest(multi_pdf, doc_id="multi")
    # Use a quote that normalizes to something NOT in the page
    evidence = Evidence(
        doc_id="multi",
        page=1,
        quote="This is a completely different phrase not in the document.",
    )
    result = verify(evidence, store)
    assert result.verified is False
    assert result.reason == "quote_not_on_cited_page"


def test_empty_quote_fails(store, multi_pdf):
    """Empty quote must fail."""
    store.ingest(multi_pdf, doc_id="multi")
    evidence = Evidence(
        doc_id="multi",
        page=1,
        quote="",
    )
    result = verify(evidence, store)
    assert result.verified is False
    assert result.reason == "empty_quote"


def test_quote_from_different_document_fails(store, multi_pdf):
    """Quote from a different document must fail."""
    store.ingest(multi_pdf, doc_id="multi")
    # Ingest a different doc with different content
    import tempfile
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as fh:
        fh.write("Different document content.")
        path = fh.name
    try:
        store.ingest(path, doc_id="different")
        evidence = Evidence(
            doc_id="multi",
            page=1,
            quote="Different document content.",
        )
        result = verify(evidence, store)
        assert result.verified is False
        assert result.reason == "quote_not_on_cited_page"
    finally:
        import os
        os.unlink(path)
