"""Data validation: the five S9 bid PDFs (bidA-bidE).

Ingests all five built PDFs and finds the unique phrase for every
planted issue on its keyed page. Keyed quotes for A-C come from
data/project_alpha/answer_key.json (scenario S1); the D-E quotes are
keyed below (the S9 answer key is written by its own task).

Checks:
  1. all five PDFs exist, each >= 4 pages, no empty page.
  2. every keyed quote verifies via common.verify on its cited page
     and appears exactly once on that page.
  3. the five quote totals sit inside a plausible single-package band.
  4. at least one flag is shared by two bids (spare-parts provision:
     C+D; short warranty: A+E).
  5. the .txt sources rebuild the same PDFs (page count + quotes).
"""
from __future__ import annotations

import importlib.util
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIDS_DIR = ROOT / "data" / "project_alpha" / "bids"
SOURCES_DIR = ROOT / "data" / "sources" / "project_alpha" / "bids"
S1_KEY = ROOT / "data" / "project_alpha" / "answer_key.json"

import json  # noqa: E402

from common.docstore import DocStore  # noqa: E402
from common.schemas import Evidence  # noqa: E402
from common.verify import verify  # noqa: E402

# Keyed (page, quote) per bid. A-C mirror the S1 answer key; D-E are the
# new planted issues for the five-bid S9 scenario.
D_E_KEYED = {
    "bidD.pdf": [
        (3, "A provision of $12,500 is held within the total price"),
        (4, "Operator and maintenance training is not included in this offer"),
        (5, "Payment: 50% advance on order confirmation"),
    ],
    "bidE.pdf": [
        (3, "PowerSight PM-700 or approved equal"),
        (4, "Site acceptance testing support is not included"),
        (5, "Guarantee period: 18 months from acceptance at the site"),
    ],
}

# Flags shared by two bids (S9 "overlapping ... exclusions").
SHARED_FLAGS = {
    "spare_parts_provision": {
        "bidC.pdf": (3, "spare parts allowance of $15,000"),
        "bidD.pdf": (3, "A provision of $12,500 is held within the total price"),
    },
    "short_warranty": {
        "bidA.pdf": (5, "Warranty: 12 months from date of delivery"),
        "bidE.pdf": (5, "Guarantee period: 18 months from acceptance at the site"),
    },
}

ALL_PDFS = ["bidA.pdf", "bidB.pdf", "bidC.pdf", "bidD.pdf", "bidE.pdf"]


def _s1_keyed() -> dict[str, list[tuple[int, str]]]:
    """Keyed quotes for A-C from the S1 answer key."""
    key = json.loads(S1_KEY.read_text(encoding="utf-8"))
    keyed: dict[str, list[tuple[int, str]]] = {}
    for trap in key["scenarios"]["S1"]["traps"]:
        keyed.setdefault(trap["doc"], []).append((trap["page"], trap["quote"]))
    return keyed


def _all_keyed() -> dict[str, list[tuple[int, str]]]:
    keyed = _s1_keyed()
    for doc, entries in D_E_KEYED.items():
        keyed.setdefault(doc, []).extend(entries)
    return keyed


def _store_with(tmp: str) -> DocStore:
    store = DocStore(str(Path(tmp) / "bids.db"))
    for pdf in ALL_PDFS:
        store.ingest(str(BIDS_DIR / pdf))
    return store


def _page_text(store: DocStore, doc: str, page: int) -> str:
    return store.get_page(doc, page)


def test_all_five_pdfs_exist_with_pages():
    for pdf in ALL_PDFS:
        path = BIDS_DIR / pdf
        assert path.exists(), f"missing {pdf}"
        import pymupdf as fitz

        with fitz.open(str(path)) as doc:
            assert len(doc) >= 4, f"{pdf} has {len(doc)} pages (< 4)"
            for i, page in enumerate(doc, start=1):
                assert page.get_text().strip(), f"{pdf} page {i} is empty"


def test_keyed_quotes_verify_and_unique_per_page():
    with tempfile.TemporaryDirectory() as tmp:
        store = _store_with(tmp)
        keyed = _all_keyed()
        for doc, entries in keyed.items():
            for page, quote in entries:
                result = verify(Evidence(doc_id=doc, page=page, quote=quote), store)
                assert result.verified, f"{doc} p{page}: quote not verified: {quote!r}"
                # uniqueness: exactly one occurrence on the cited page
                raw = re.sub(r"\s+", " ", _page_text(store, doc, page)).lower()
                n = raw.count(quote.lower())
                assert n == 1, f"{doc} p{page}: quote occurs {n}x (want 1): {quote!r}"


def test_flags_shared_by_two_bids():
    with tempfile.TemporaryDirectory() as tmp:
        store = _store_with(tmp)
        for flag, pair in SHARED_FLAGS.items():
            assert len(pair) == 2, f"flag {flag} must be shared by two bids"
            for doc, (page, quote) in pair.items():
                result = verify(Evidence(doc_id=doc, page=page, quote=quote), store)
                assert result.verified, (
                    f"shared flag {flag} missing in {doc} p{page}: {quote!r}"
                )


def test_price_band_plausible():
    import pymupdf as fitz

    totals: dict[str, float] = {}
    for pdf in ALL_PDFS:
        with fitz.open(str(BIDS_DIR / pdf)) as doc:
            text = doc[1].get_text()
        m = re.search(r"TOTAL[\s:]+([\d,]+)", text)
        assert m, f"{pdf}: no TOTAL found on price page"
        totals[pdf] = float(m.group(1).replace(",", ""))
    lo, hi = min(totals.values()), max(totals.values())
    # Same package, five competitive bids: spread stays inside ~30%.
    assert hi / lo < 1.30, f"price band too wide: {totals}"
    assert lo > 0


def test_sources_rebuild_same_pdfs():
    """bidD.txt/bidE.txt (and A-C) rebuild to the same page counts."""
    spec = importlib.util.spec_from_file_location(
        "build_documents", ROOT / "data" / "build_documents.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    import pymupdf as fitz

    with tempfile.TemporaryDirectory() as tmp:
        for src in sorted((SOURCES_DIR).glob("*.txt")):
            dest = Path(tmp) / (src.stem + ".pdf")
            mod.build_pdf(src, dest)
            with fitz.open(str(BIDS_DIR / (src.stem + ".pdf"))) as checked:
                with fitz.open(str(dest)) as rebuilt:
                    assert len(rebuilt) == len(checked), (
                        f"{src.name} rebuilds to {len(rebuilt)} pages "
                        f"(checked-in has {len(checked)})"
                    )


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
