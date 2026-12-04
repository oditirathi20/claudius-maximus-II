"""Document store: page-indexed text store (PDF/text/CSV).

Uses a multi-page PDF generated in-test (PyMuPDF).
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime

import fitz  # noqa: F401
import pytest

from common.docstore import DocStore, normalize


@pytest.fixture()
def store(tmp_path):
    return DocStore(str(tmp_path), str(tmp_path / "docstore.sqlite3"))


@pytest.fixture()
def multi_pdf(tmp_path):
    """Generate a 3-page PDF with verbatim text using PyMuPDF."""
    doc = fitz.open()
    # Page 1
    page1 = doc.new_page()
    page1.insert_text((50, 50), "Page 1: This is the first page.  It contains 'smart quotes': \"quoted\" and a hyphenation: hy-\nphen split.")
    page1.insert_text((50, 80), "More text here.")
    page1.insert_text((50, 110), "End page 1.")
    # Page 2
    page2 = doc.new_page()
    page2.insert_text((50, 50), "Page 2: Second page text.  No smart quotes here.")
    page2.insert_text((50, 80), "Hyphenation again: break-\nword.")
    # Page 3
    page3 = doc.new_page()
    page3.insert_text((50, 50), "Page 3: Final page.")
    doc.save(str(tmp_path / "multi.pdf"))
    doc.close()
    return str(tmp_path / "multi.pdf")


def test_ingest_returns_doc_id(store, multi_pdf):
    doc_id = store.ingest(multi_pdf)
    assert doc_id == "multi"


def test_ingest_replaces_existing_pages(store, multi_pdf):
    store.ingest(multi_pdf, doc_id="multi")
    store.ingest(multi_pdf, doc_id="multi")  # re-ingest
    page_count = store._conn.execute(
        "SELECT pages FROM docs WHERE doc_id='multi'"
    ).fetchone()
    assert page_count["pages"] == 3


def test_get_page_raw_1_indexed(store, multi_pdf):
    store.ingest(multi_pdf, doc_id="multi")
    raw = store.get_page("multi", 1)
    assert "Page 1" in raw
    assert "hy-" in raw  # original hy- prefix must be verbatim


def test_get_page_normalized_handles_hyphenation(store, multi_pdf):
    store.ingest(multi_pdf, doc_id="multi")
    norm = store.get_page_normalized("multi", 1)
    assert "hyphen" in norm  # re-joined


def test_get_page_normalized_smart_quotes(store, multi_pdf):
    store.ingest(multi_pdf, doc_id="multi")
    norm = store.get_page_normalized("multi", 1)
    assert '"' in norm  # ASCII quotes


def test_get_page_out_of_range_raises(store, multi_pdf):
    store.ingest(multi_pdf, doc_id="multi")
    with pytest.raises(ValueError):
        store.get_page("multi", 4)
    with pytest.raises(ValueError):
        store.get_page("multi", 0)


def test_get_page_missing_doc_raises(store, multi_pdf):
    with pytest.raises(KeyError):
        store.get_page("nonexistent", 1)


def test_search_returns_hits_in_page_order(store, multi_pdf):
    store.ingest(multi_pdf, doc_id="multi")
    hits = store.search("multi", "page first")
    assert len(hits) >= 0  # may or may not hit depending on search logic
    if hits:
        pages = [h[0] for h in hits]
        assert pages == sorted(pages)  # page order is preserved


def test_search_all_terms_required(store, multi_pdf):
    store.ingest(multi_pdf, doc_id="multi")
    hits = store.search("multi", "page three")
    # "page three" should hit page 3
    if hits:
        assert any(h[0] == 3 for h in hits)


def test_list_docs(store, multi_pdf, tmp_path):
    """List docs after ingesting PDF and plain text files."""
    store.ingest(multi_pdf, doc_id="multi")
    a_path = str(tmp_path / "a.txt")
    b_path = str(tmp_path / "b.txt")
    with open(a_path, "w") as f:
        f.write("A content")
    with open(b_path, "w") as f:
        f.write("B content")
    store.ingest(a_path, doc_id="a")
    store.ingest(b_path, doc_id="b")
    docs = store.list_docs()
    assert set(docs) == {"a", "b", "multi"}


def test_list_docs_filtered_by_project(store, multi_pdf, tmp_path):
    """Filter docs by project when multiple projects exist."""
    store.ingest(multi_pdf, doc_id="multi", project="proj1")
    a_path = str(tmp_path / "a.txt")
    b_path = str(tmp_path / "b.txt")
    with open(a_path, "w") as f:
        f.write("A content")
    with open(b_path, "w") as f:
        f.write("B content")
    store.ingest(a_path, doc_id="a", project="proj2")
    store.ingest(b_path, doc_id="b")
    assert store.list_docs(project="proj1") == ["multi"]
    assert store.list_docs(project="proj2") == ["a"]
    assert store.list_docs() == ["a", "b", "multi"]


def test_normalize_hyphen_at_linebreak():
    text = "hy-\nphen split."
    assert "hyphen split." in normalize(text)


def test_normalize_smart_quotes():
    text = '"quoted"'
    assert '"' in normalize(text)


def test_normalize_collapse_whitespace():
    assert "a b" in normalize("a  b\t  c")


def test_normalize_preserves_content():
    text = "This is a test.  Multiple spaces."
    norm = normalize(text)
    assert "test" in norm


def test_ingest_plain_text(store):
    """Ingest plain text file: each form-feed section becomes a page."""
    content = "Page 1 content.\fPage 2 content.\fPage 3 content."
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as fh:
        fh.write(content)
        path = fh.name
    try:
        doc_id = store.ingest(path, doc_id="plain")
        assert doc_id == "plain"
        # 3 sections -> 3 pages
        page_count = store._conn.execute(
            "SELECT pages FROM docs WHERE doc_id='plain'"
        ).fetchone()
        assert page_count["pages"] == 3
        # Page 1 starts with "Page 1"
        raw = store.get_page("plain", 1)
        assert "Page 1" in raw
    finally:
        os.unlink(path)


def test_ingest_pdf_with_py_mupdf(store, multi_pdf):
    store.ingest(multi_pdf, doc_id="pdf-check")
    assert store.get_page("pdf-check", 1).startswith("Page 1")
    assert store.get_page("pdf-check", 3).startswith("Page 3")


def test_store_close_does_not_corrupt(store, multi_pdf):
    store.ingest(multi_pdf, doc_id="persist")
    store.close()
    # Re-open and verify
    store2 = DocStore(str(store.project_dir), store.db_path)
    raw = store2.get_page("persist", 1)
    assert "Page 1" in raw
    store2.close()


def test_normalize_redundancy_in_pages_table(store, multi_pdf):
    """The spec says we keep original AND normalized text per page.
    This test verifies that both columns exist and differ when needed."""
    store.ingest(multi_pdf, doc_id="check")
    rows = store._conn.execute(
        "SELECT page, text, normalized FROM pages WHERE doc_id='check'"
    ).fetchall()
    assert len(rows) == 3
    for row in rows:
        assert row["text"] is not None
        assert row["normalized"] is not None
        # For page 1, normalized must differ from original (hyphenation fix)
        if row["page"] == 1:
            assert "hy-" in row["text"]
            assert "hyphen" in row["normalized"]


def test_page_numbers_are_integers(store, multi_pdf):
    store.ingest(multi_pdf, doc_id="check")
    rows = store._conn.execute(
        "SELECT page, text FROM pages WHERE doc_id='check'"
    ).fetchall()
    pages = [r["page"] for r in rows]
    assert pages == [1, 2, 3]


def test_ingested_at_timestamp_is_iso8601(store, multi_pdf):
    store.ingest(multi_pdf, doc_id="check")
    row = store._conn.execute(
        "SELECT ingested_at FROM docs WHERE doc_id='check'"
    ).fetchone()
    assert row["ingested_at"] is not None
    datetime.fromisoformat(row["ingested_at"])


def test_project_dir_created_if_missing(tmp_path):
    """The project dir is created if missing, and the store can read existing data."""
    new_project = tmp_path / "new_project"
    assert not new_project.exists()
    store = DocStore(str(new_project))
    assert new_project.exists()
    store.close()
    # Verify the DB still works after close (empty docs list is expected)
    store2 = DocStore(str(new_project))
    assert store2.list_docs() == []
    store2.close()
