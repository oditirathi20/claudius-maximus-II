"""Document store: page indexing for PDF, text and CSV."""
import pymupdf as fitz
import pytest

from common.docstore import DocStore
from common.schemas import Evidence
from common.verify import verify


def test_pdf_pages_and_verification(tmp_path) -> None:
    pdf = fitz.open()
    for text in ("Scope of supply", "Startup and commissioning by others."):
        pdf.new_page().insert_text((72, 72), text)
    pdf.new_page()  # blank, like a scan with no text layer
    pdf.save(tmp_path / "bid.pdf")
    store = DocStore(str(tmp_path))
    doc = store.ingest("bid.pdf")
    assert store.page_count(doc) == 3
    assert store.empty_pages(doc) == [3]
    assert store.search(doc, "commissioning")[0][0] == 2
    assert verify(Evidence(doc_id=doc, page=2, quote="commissioning by others"), store).verified
    assert not verify(Evidence(doc_id=doc, page=1, quote="commissioning by others"), store).verified
    with pytest.raises(KeyError):
        store.get_page(doc, 4)


def test_text_pages_csv_persistence_and_id_clash(tmp_path) -> None:
    folder = tmp_path / "project_alpha"
    (folder / "other").mkdir(parents=True)
    (folder / "spec.txt").write_text("page one\fpage two", encoding="utf-8")
    (folder / "pos.csv").write_text("po_id,item\nPO-1,Switchgear\n", encoding="utf-8")
    (folder / "other" / "spec.txt").write_text("different", encoding="utf-8")
    db = str(tmp_path / "docs.db")
    store = DocStore(str(folder), db)
    store.ingest("spec.txt")
    store.ingest("pos.csv")
    store.ingest("spec.txt")  # refresh is fine
    with pytest.raises(ValueError):
        store.ingest("other/spec.txt")
    store.close()
    reopened = DocStore(str(folder), db)
    assert reopened.get_page("spec.txt", 2) == "page two"
    assert reopened.list_docs("alpha") == ["pos.csv", "spec.txt"]
    assert reopened.list_docs("beta") == []
