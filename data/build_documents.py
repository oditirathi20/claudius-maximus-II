"""Render the synthetic text sources in data/sources/ into PDFs.

Run: python data/build_documents.py
A line reading ---PAGE--- in a source file starts a new PDF page.
"""
from __future__ import annotations

from pathlib import Path

import pymupdf as fitz

DATA = Path(__file__).resolve().parent
PAGE_BREAK = chr(10) + "---PAGE---" + chr(10)


def build(source: Path) -> Path:
    target = DATA / source.relative_to(DATA / "sources").with_suffix(".pdf")
    target.parent.mkdir(parents=True, exist_ok=True)
    pdf = fitz.open()
    for text in source.read_text(encoding="utf-8").split(PAGE_BREAK):
        page = pdf.new_page()
        box = fitz.Rect(50, 50, page.rect.width - 40, page.rect.height - 50)
        if page.insert_textbox(box, text.strip(), fontsize=10, fontname="cour") < 0:
            raise ValueError(f"{source.name}: a page does not fit")
    pdf.set_metadata({})
    pdf.save(target, deflate=True, no_new_id=True)
    return target


if __name__ == "__main__":
    for src in sorted((DATA / "sources").rglob("*.txt")):
        print(build(src))
