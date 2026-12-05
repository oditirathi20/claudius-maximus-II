"""Data validation: the three Project Beta chiller bid PDFs (S8 held-out).

Ingests all three built PDFs and finds the unique phrase for every planted
issue on its keyed page. Keyed quotes come from
data/project_beta/answer_key.json (scenario S8).

Checks:
  1. all three PDFs exist, each >= 4 pages, no empty page.
  2. every keyed quote verifies via common.verify on its cited page and
     appears exactly once on that page.
  3. generalization boundary: no Alpha switchgear fact appears in Beta
     data (vendor names, keyed quotes, r-NNN row ids, "Project Alpha",
     the word "switchgear", Alpha scenario rankings).
  4. the three quoted totals sit inside a plausible single-package band.
  5. the .txt sources rebuild the same PDFs (page counts).
"""
from __future__ import annotations

import importlib.util
import json
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BETA = ROOT / "data" / "project_beta"
BIDS_DIR = BETA / "bids"
SOURCES_DIR = ROOT / "data" / "sources" / "project_beta" / "bids"
BETA_KEY = BETA / "answer_key.json"
ALPHA_KEY = ROOT / "data" / "project_alpha" / "answer_key.json"
ALPHA_SOURCES = ROOT / "data" / "sources" / "project_alpha" / "bids"

from common.docstore import DocStore  # noqa: E402
from common.schemas import Evidence  # noqa: E402
from common.verify import verify  # noqa: E402

ALL_PDFS = ["bidA.pdf", "bidB.pdf", "bidC.pdf"]


def _s8_keyed() -> list[tuple[str, int, str]]:
    """(doc, page, quote) for every S8 trap, from the Beta answer key."""
    key = json.loads(BETA_KEY.read_text(encoding="utf-8"))
    return [
        (trap["doc"], trap["page"], trap["quote"])
        for trap in key["scenarios"]["S8"]["traps"]
    ]


def _beta_texts() -> list[str]:
    """Every text surface in Beta data: sources, PDFs, answer key."""
    import pymupdf as fitz

    texts: list[str] = []
    for src in sorted(SOURCES_DIR.glob("*.txt")):
        texts.append(src.read_text(encoding="utf-8"))
    for pdf in ALL_PDFS:
        with fitz.open(str(BIDS_DIR / pdf)) as doc:
            for page in doc:
                texts.append(page.get_text())
    texts.append(BETA_KEY.read_text(encoding="utf-8"))
    return texts


def test_all_three_pdfs_exist_with_pages():
    import pymupdf as fitz

    for pdf in ALL_PDFS:
        path = BIDS_DIR / pdf
        assert path.exists(), f"missing {pdf}"
        with fitz.open(str(path)) as doc:
            assert len(doc) >= 4, f"{pdf} has {len(doc)} pages (< 4)"
            for i, page in enumerate(doc, start=1):
                assert page.get_text().strip(), f"{pdf} page {i} is empty"


def test_keyed_quotes_verify_and_unique_per_page():
    with tempfile.TemporaryDirectory() as tmp:
        store = DocStore(str(Path(tmp) / "bids.db"))
        for pdf in ALL_PDFS:
            store.ingest(str(BIDS_DIR / pdf))
        keyed = _s8_keyed()
        assert keyed, "S8 key has no traps"
        for doc, page, quote in keyed:
            result = verify(Evidence(doc_id=doc, page=page, quote=quote), store)
            assert result.verified, f"{doc} p{page}: quote not verified: {quote!r}"
            # uniqueness: exactly one occurrence on the cited page
            raw = re.sub(r"\s+", " ", store.get_page(doc, page)).lower()
            n = raw.count(quote.lower())
            assert n == 1, f"{doc} p{page}: quote occurs {n}x (want 1): {quote!r}"


def test_no_alpha_facts_in_beta_data():
    beta_text = "\n".join(_beta_texts())
    beta_norm = re.sub(r"\s+", " ", beta_text).lower()

    # 1. Alpha vendor names (first line of each Alpha bid source).
    for src in sorted(ALPHA_SOURCES.glob("*.txt")):
        vendor = src.read_text(encoding="utf-8").splitlines()[0].strip()
        assert vendor, f"blank vendor line in {src}"
        assert vendor.lower() not in beta_norm, (
            f"Alpha vendor {vendor!r} appears in Beta data"
        )

    # 2. Alpha keyed quotes (every scenario in the Alpha key).
    alpha_key = json.loads(ALPHA_KEY.read_text(encoding="utf-8"))
    alpha_quotes = {
        trap["quote"]
        for scen in alpha_key["scenarios"].values()
        for trap in scen["traps"]
    }
    for quote in sorted(alpha_quotes):
        assert quote.lower() not in beta_norm, (
            f"Alpha keyed quote {quote!r} appears in Beta data"
        )

    # 3. No Alpha switchgear row ids (r-NNN) or project name anywhere.
    assert not re.search(r"r-\d{3}", beta_text), (
        "Alpha switchgear row ids (r-NNN) appear in Beta data"
    )
    assert "project alpha" not in beta_norm, (
        "'Project Alpha' appears in Beta data"
    )
    assert "switchgear" not in beta_norm, (
        "the word 'switchgear' appears in Beta data"
    )

    # 4. Beta rankings must not reuse an Alpha scenario ranking.
    beta_key = json.loads(BETA_KEY.read_text(encoding="utf-8"))
    beta_rankings = {
        (tuple(r["before"]), tuple(r["after"]))
        for r in (
            beta_key["scenarios"][name]["expected_rankings"]
            for name in beta_key["scenarios"]
        )
    }
    alpha_rankings = [
        (tuple(scen["expected_rankings"]["before"]), tuple(scen["expected_rankings"]["after"]))
        for scen in alpha_key["scenarios"].values()
    ]
    for ranking in beta_rankings:
        assert ranking not in alpha_rankings, (
            f"Beta ranking {ranking} reuses an Alpha scenario ranking"
        )


def test_beta_vendors_are_distinct():
    vendors = [
        src.read_text(encoding="utf-8").splitlines()[0].strip()
        for src in sorted(SOURCES_DIR.glob("*.txt"))
    ]
    assert len(vendors) == 3
    assert len(set(vendors)) == 3, f"vendors are not distinct: {vendors}"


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
    # Same package, three competitive bids: spread stays inside ~30%.
    assert hi / lo < 1.30, f"price band too wide: {totals}"
    assert lo > 0


def test_sources_rebuild_same_pdfs():
    spec = importlib.util.spec_from_file_location(
        "build_documents", ROOT / "data" / "build_documents.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    import pymupdf as fitz

    with tempfile.TemporaryDirectory() as tmp:
        for src in sorted(SOURCES_DIR.glob("*.txt")):
            dest = Path(tmp) / (src.stem + ".pdf")
            mod.build_pdf(src, dest)
            with fitz.open(str(BIDS_DIR / (src.stem + ".pdf"))) as checked:
                with fitz.open(str(dest)) as rebuilt:
                    assert len(rebuilt) == len(checked), (
                        f"{src.name} rebuilds to {len(rebuilt)} pages "
                        f"(built has {len(checked)})"
                    )


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
