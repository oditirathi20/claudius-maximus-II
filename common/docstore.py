"""Document store: ingest PDFs/text/CSV into a page-indexed text store.

See docs/shared_infrastructure.md §2. Both the original and the normalized
text are kept per page.

- PDF pages come from PyMuPDF. No OCR: a scanned page is stored empty (check
  `empty_pages`), so quotes against it fail verification.
- Text files (.txt/.md) are split into pages on form feed (\\f).
- CSV/JSON files are a single page.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from .verify import normalize

SUPPORTED = {".pdf", ".txt", ".md", ".csv", ".json"}


class DocStore:
    def __init__(self, project_dir: str, db_path: str | None = None) -> None:
        """`db_path` persists pages across processes; default is in-memory."""
        self.project_dir = Path(project_dir)
        if db_path:
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path or ":memory:")
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY, path TEXT NOT NULL, pages INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pages (
                doc_id TEXT NOT NULL, page INTEGER NOT NULL,
                text TEXT NOT NULL, normalized TEXT NOT NULL,
                PRIMARY KEY (doc_id, page)
            );
            """
        )

    def close(self) -> None:
        self._conn.close()

    # ------------------------------------------------------------- ingest

    def _resolve(self, path: str) -> Path:
        p = Path(path)
        if not p.is_absolute() and (self.project_dir / p).exists():
            p = self.project_dir / p
        if not p.is_file():
            raise FileNotFoundError(f"document not found: {path}")
        return p.resolve()

    @staticmethod
    def _extract(path: Path) -> list[str]:
        suffix = path.suffix.lower()
        if suffix not in SUPPORTED:
            raise ValueError(f"unsupported document type: {path.name}")
        if suffix == ".pdf":
            import fitz  # PyMuPDF

            with fitz.open(path) as pdf:
                return [page.get_text("text", sort=True) for page in pdf]
        text = path.read_text(encoding="utf-8-sig")
        if suffix in {".txt", ".md"}:
            pages = text.split("\f")
            if len(pages) > 1 and not pages[-1].strip():
                pages.pop()
            return pages
        return [text]

    def ingest(self, path: str, doc_id: str | None = None) -> str:
        """Ingest one file; returns its doc_id (default: the file name).

        Re-ingesting the same file refreshes it. Reusing a doc_id for a
        different file is an error, so a citation can never change target.
        """
        resolved = self._resolve(path)
        doc_id = doc_id or resolved.name
        row = self._conn.execute(
            "SELECT path FROM documents WHERE doc_id=?", (doc_id,)
        ).fetchone()
        if row and row[0] != str(resolved):
            raise ValueError(f"doc_id {doc_id!r} already used by {row[0]}")
        pages = self._extract(resolved)
        with self._conn:
            self._conn.execute("DELETE FROM pages WHERE doc_id=?", (doc_id,))
            self._conn.execute(
                "INSERT OR REPLACE INTO documents VALUES (?,?,?)",
                (doc_id, str(resolved), len(pages)),
            )
            self._conn.executemany(
                "INSERT INTO pages VALUES (?,?,?,?)",
                [(doc_id, n, t, normalize(t)) for n, t in enumerate(pages, 1)],
            )
        return doc_id

    # -------------------------------------------------------------- reads

    def _page_row(self, doc_id: str, page: int) -> tuple[str, str]:
        row = self._conn.execute(
            "SELECT text, normalized FROM pages WHERE doc_id=? AND page=?", (doc_id, page)
        ).fetchone()
        if row is None:
            raise KeyError(f"{doc_id} page {page}")
        return row

    def get_page(self, doc_id: str, page: int) -> str:
        """Raw text of a page (1-indexed). Raises KeyError if absent."""
        return self._page_row(doc_id, page)[0]

    def get_page_normalized(self, doc_id: str, page: int) -> str:
        return self._page_row(doc_id, page)[1]

    def page_count(self, doc_id: str) -> int:
        row = self._conn.execute(
            "SELECT pages FROM documents WHERE doc_id=?", (doc_id,)
        ).fetchone()
        if row is None:
            raise KeyError(doc_id)
        return row[0]

    def empty_pages(self, doc_id: str) -> list[int]:
        """Pages with no extractable text (likely scanned): hand to a human."""
        return [
            n
            for n in range(1, self.page_count(doc_id) + 1)
            if not self.get_page_normalized(doc_id, n)
        ]

    def search(self, doc_id: str, query: str) -> list[tuple[int, str]]:
        """Pages containing any query word, best first, as (page, snippet)."""
        self.page_count(doc_id)  # KeyError for unknown doc
        terms = [t for t in re.findall(r"\w+", normalize(query)) if len(t) > 1]
        hits = []
        rows = self._conn.execute(
            "SELECT page, normalized FROM pages WHERE doc_id=? ORDER BY page", (doc_id,)
        )
        for page, text in rows:
            found = [t for t in terms if t in text]
            if found:
                at = text.find(found[0])
                hits.append((len(found), page, text[max(0, at - 60) : at + 140]))
        hits.sort(key=lambda h: (-h[0], h[1]))
        return [(page, snippet) for _, page, snippet in hits]

    def list_docs(self, project: str | None = None) -> list[str]:
        """All doc_ids; with `project`, only files under a folder matching it."""
        rows = self._conn.execute("SELECT doc_id, path FROM documents ORDER BY doc_id")
        out = []
        for doc_id, path in rows:
            if project and not {project, f"project_{project}"} & set(Path(path).parts):
                continue
            out.append(doc_id)
        return out
