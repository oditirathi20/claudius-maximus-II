"""Document store: ingest PDFs/text/CSV into a page-indexed text store.

See docs/shared_infrastructure.md §2.
Keep original AND normalized text per page so verification is robust.
"""
from __future__ import annotations


class DocStore:
    """TODO(docstore): PyMuPDF for text extraction (pdfplumber for tables if
    needed; OCR fallback only if required)."""

    def __init__(self, project_dir: str, db_path: str | None = None) -> None:
        raise NotImplementedError

    def ingest(self, path: str, doc_id: str | None = None) -> str:
        """Ingest one file; returns its doc_id."""
        raise NotImplementedError

    def get_page(self, doc_id: str, page: int) -> str:
        """Raw text of a page (1-indexed)."""
        raise NotImplementedError

    def get_page_normalized(self, doc_id: str, page: int) -> str:
        raise NotImplementedError

    def search(self, doc_id: str, query: str) -> list[tuple[int, str]]:
        """Keyword search; returns (page, snippet) hits. Embeddings optional."""
        raise NotImplementedError

    def list_docs(self, project: str | None = None) -> list[str]:
        raise NotImplementedError
