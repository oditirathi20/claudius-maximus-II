"""Verify every keyed quote in data/project_alpha/answer_key.json against the
cited PDF page using common.verify.

Run from the repo root:  .venv/bin/python data/verify_answer_key.py
Exit 0 = all quotes verify, 1 = at least one fails.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common.docstore import DocStore  # noqa: E402
from common.schemas import Evidence  # noqa: E402
from common.verify import verify  # noqa: E402


def main() -> int:
    key_path = ROOT / "data" / "project_alpha" / "answer_key.json"
    key = json.loads(key_path.read_text(encoding="utf-8"))
    s1 = key["scenarios"]["S1"]

    bids_dir = ROOT / "data" / "project_alpha" / "bids"
    with tempfile.TemporaryDirectory() as tmp:
        store = DocStore(str(Path(tmp) / "verify.db"))
        for pdf in ("bidA.pdf", "bidB.pdf", "bidC.pdf"):
            p = bids_dir / pdf
            if not p.exists():
                print(f"FAIL missing PDF {p}")
                return 1
            store.ingest(str(p))

        failures = 0
        for trap in s1["traps"]:
            doc, page, quote = trap["doc"], trap["page"], trap["quote"]
            result = verify(Evidence(doc_id=doc, page=page, quote=quote), store)
            ok = result.verified
            failures += 0 if ok else 1
            print(
                f"{'PASS' if ok else 'FAIL'} {trap['id']} {doc} p{page} "
                f"[{quote!r}] verified={ok}"
            )

        before = s1["expected_rankings"]["before"]
        after = s1["expected_rankings"]["after"]
        if after == before:
            print("FAIL expected_rankings.after must differ from before")
            failures += 1
        else:
            print(f"PASS rankings before={before} after={after} (differ)")

    if failures:
        print(f"RESULT: {failures} failure(s)")
        return 1
    print("RESULT: all keyed quotes verify")
    return 0


if __name__ == "__main__":
    sys.exit(main())
