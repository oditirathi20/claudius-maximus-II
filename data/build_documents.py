"""Build PDF documents from source text files.

Reads source .txt files with ---PAGE--- markers and generates one PDF
per source file. Each ---PAGE--- marker becomes a page break in the PDF.

Usage: .venv/bin/python data/build_documents.py
Run from the repo root.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Ensure repo root is on the path
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def build_pdf(source: Path, dest: Path) -> int:
    """Build a PDF from a source text file. Returns page count."""
    import pymupdf as fitz

    text = source.read_text(encoding="utf-8")
    pages = text.split("---PAGE---")
    pages = [p.strip() for p in pages if p.strip()]

    doc = fitz.open()  # new empty PDF

    for page_text in pages:
        page = doc.new_page(width=612, height=792)  # US Letter
        # Write text in a simple block
        # Use insert_text for simple text placement
        y = 36  # 0.5 inch margin
        for line in page_text.split("\n"):
            if y > 756:  # 0.5 inch bottom margin
                break
            page.insert_text(
                (36, y),
                line[:95],  # max ~95 chars per line
                fontsize=10,
                fontname="helv",
            )
            y += 14  # line spacing
        # Add page number footer
        doc[-1].insert_text(
            (576, 770),
            f"{len(doc)}/",
            fontsize=8,
            fontname="helv",
        )

    doc.save(str(dest))
    doc.close()
    return len(pages)


PROJECTS = ("project_alpha", "project_beta")


def build_project(project: str) -> None:
    sources_dir = ROOT / "data" / "sources" / project / "bids"
    if not sources_dir.exists():
        print(f"  {project}: no sources, skipping")
        return
    dest_dir = ROOT / "data" / project / "bids"
    dest_dir.mkdir(parents=True, exist_ok=True)

    for src in sorted(sources_dir.glob("*.txt")):
        dest = dest_dir / src.with_suffix(".pdf").name
        n = build_pdf(src, dest)
        print(f"  {project}: {src.name} -> {dest.name} ({n} pages)")


def main() -> None:
    for project in PROJECTS:
        build_project(project)


if __name__ == "__main__":
    main()
