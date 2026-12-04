"""Document store: ingest PDFs/text/CSV into a page-indexed text store.

See docs/shared_infrastructure.md §2.
Keep original AND normalized text per page so verification is robust.
"""
from __future__ import annotations

import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

# PyMuPDF
import fitz  # noqa: F401  (imported so a broken install fails at import time)

_WS_RE = re.compile(r"\s+")
_HYPHEN_LINEBREAK_RE = re.compile(r"(\w)-\n([a-z])")
_QUOTE_MAP = {
    "\u2018": "'",  # '
    "\u2019": "'",  # '
    "\u201a": "'",
    "\u201b": "'",
    "\u201c": '"',  # "
    "\u201d": '"',  # "
    "\u201e": '"',
    "\u2013": "-",  # en dash
    "\u2014": "-",  # em dash
    "\u00a0": " ",  # nbsp
}


def normalize(text: str) -> str:
    """Robust normalization for verification (spec §2):

    - re-join words hyphen-split at line breaks ("hy-\\nphen" -> "hyphen")
    - smart quotes/dashes -> ASCII
    - collapse all whitespace runs to single spaces
    """
    text = _HYPHEN_LINEBREAK_RE.sub(r"\1\2", text)
    for k, v in _QUOTE_MAP.items():
        text = text.replace(k, v)
    return _WS_RE.sub(" ", text).strip()


class DocStore:
    """Page-indexed text store (SQLite) over PDF/text/CSV files.

    Tables:
      docs(doc_id PRIMARY KEY, project, path, pages, ingested_at)
      pages(doc_id, page, text, normalized, PRIMARY KEY(doc_id, page))
    The `pages` table IS the simple chunk index: one row per page.
    """

    def __init__(self, project_dir: str, db_path: str | None = None) -> None:
        self.project_dir = str(project_dir)
        os.makedirs(self.project_dir, exist_ok=True)
        self.db_path = str(db_path or os.path.join(self.project_dir, "docstore.sqlite3"))
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS docs ("
            " doc_id TEXT PRIMARY KEY,"
            " project TEXT,"
            " path TEXT,"
            " pages INTEGER NOT NULL,"
            " ingested_at TEXT)"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS pages ("
            " doc_id TEXT NOT NULL,"
            " page INTEGER NOT NULL,"
            " text TEXT NOT NULL,"
            " normalized TEXT NOT NULL,"
            " PRIMARY KEY (doc_id, page))"
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # ------------------------------------------------------------- ingest

    def ingest(self, path: str, doc_id: str | None = None, project: str | None = None) -> str:
        """Ingest one file (PDF via PyMuPDF, text/CSV as plain pages);
        returns its doc_id. Re-ingesting a doc_id replaces its pages."""
        path = str(path)
        pages = self._extract_pages(path)
        if doc_id is None:
            doc_id = Path(path).stem
        now = datetime.now(timezone.utc).isoformat()
        with self._conn:
            self._conn.execute("DELETE FROM pages WHERE doc_id=?", (doc_id,))
            self._conn.execute(
                "INSERT INTO docs (doc_id, project, path, pages, ingested_at) "
                "VALUES (?,?,?,?,?) "
                "ON CONFLICT(doc_id) DO UPDATE SET "
                "project=excluded.project, path=excluded.path, "
                "pages=excluded.pages, ingested_at=excluded.ingested_at",
                (doc_id, project, path, len(pages), now),
            )
            self._conn.executemany(
                "INSERT INTO pages (doc_id, page, text, normalized) VALUES (?,?,?,?)",
                [
                    (doc_id, i, text, normalize(text))
                    for i, text in enumerate(pages, start=1)
                ],
            )
        return doc_id

    @staticmethod
    def _extract_pages(path: str) -> list[str]:
        if Path(path).suffix.lower() == ".pdf":
            doc = fitz.open(path)
            try:
                return [doc[i].get_text() for i in range(len(doc))]
            finally:
                doc.close()
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        # plain text (and CSV): one page per form-feed section, at least one
        return [p if p.strip() else " " for p in text.split("\f") or [" "]]

    # -------------------------------------------------------------- read

    def get_page(self, doc_id: str, page: int) -> str:
        """Raw (verbatim) text of a page (1-indexed)."""
        row = self._conn.execute(
            "SELECT text FROM pages WHERE doc_id=? AND page=?", (doc_id, page)
        ).fetchone()
        if row is None:
            self._require_doc(doc_id)
            raise ValueError(f"page {page} out of range for {doc_id}")
        return row["text"]

    def get_page_normalized(self, doc_id: str, page: int) -> str:
        row = self._conn.execute(
            "SELECT normalized FROM pages WHERE doc_id=? AND page=?", (doc_id, page)
        ).fetchone()
        if row is None:
            self._require_doc(doc_id)
            raise ValueError(f"page {page} out of range for {doc_id}")
        return row["normalized"]

    def _require_doc(self, doc_id: str) -> None:
        if self._conn.execute("SELECT 1 FROM docs WHERE doc_id=?", (doc_id,)).fetchone() is None:
            raise KeyError(doc_id)

    # ------------------------------------------------------------- search

    def search(self, doc_id: str, query: str) -> list[tuple[int, str]]:
        """Keyword search; returns (page, snippet) hits in page order.

        A page hits when every query word occurs in its normalized text
        (case-insensitive); the snippet is ~120 chars of normalized text
        around the first match of the first query word.
        """
        self._require_doc(doc_id)
        terms = query.lower().split()
        if not terms:
            return []
        hits: list[tuple[int, str]] = []
        rows = self._conn.execute(
            "SELECT page, text, normalized FROM pages WHERE doc_id=? ORDER BY page",
            (doc_id,),
        ).fetchall()
        for row in rows:
            norm = row["normalized"].lower()
            if all(t in norm for t in terms):
                first = norm.find(terms[0])
                start = max(0, first - 40)
                snippet = row["normalized"][start : start + 120].strip()
                hits.append((row["page"], snippet))
        return hits

    # ------------------------------------------------------------- docs

    def list_docs(self, project: str | None = None) -> list[str]:
        if project is None:
            rows = self._conn.execute("SELECT doc_id FROM docs ORDER BY doc_id").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT doc_id FROM docs WHERE project=? ORDER BY doc_id", (project,)
            ).fetchall()
        return [r["doc_id"] for r in rows]
