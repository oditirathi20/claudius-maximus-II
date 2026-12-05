"""Verify every keyed quote in a project answer key against the cited
PDF page using common.verify.

Covers every scenario in the key (S1, S9, S6 for project_alpha; S8 for
project_beta).

Run from the repo root:
  .venv/bin/python data/verify_answer_key.py [project]
  project: project_alpha (default) or project_beta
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


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    project = args[0] if args else "project_alpha"
    key_path = ROOT / "data" / project / "answer_key.json"
    if not key_path.exists():
        print(f"FAIL no answer key at {key_path}")
        return 1
    key = json.loads(key_path.read_text(encoding="utf-8"))
    scenarios = key["scenarios"]

    bids_dir = ROOT / "data" / project / "bids"
    # Every PDF referenced by any scenario must exist.
    needed = {
        trap["doc"]
        for scen in scenarios.values()
        for trap in scen["traps"]
    }
    for pdf in sorted(needed):
        if not (bids_dir / pdf).exists():
            print(f"FAIL missing PDF {pdf}")
            return 1

    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        store = DocStore(str(Path(tmp) / "verify.db"))
        for pdf in sorted(needed):
            store.ingest(str(bids_dir / pdf))

        for name in sorted(scenarios):
            scen = scenarios[name]
            print(f"== scenario {name} ==")
            for trap in scen["traps"]:
                doc, page, quote = trap["doc"], trap["page"], trap["quote"]
                result = verify(Evidence(doc_id=doc, page=page, quote=quote), store)
                ok = result.verified
                failures += 0 if ok else 1
                print(
                    f"{'PASS' if ok else 'FAIL'} {name} {trap['id']} {doc} p{page} "
                    f"[{quote!r}] verified={ok}"
                )

            before = scen["expected_rankings"]["before"]
            after = scen["expected_rankings"]["after"]
            # A ranking may only stay unchanged when no adder is expected:
            # adders re-price, and a re-priced scenario must flip.
            has_adders = any(
                trap.get("expected_adder_assumption") for trap in scen["traps"]
            )
            if after == before:
                if has_adders:
                    print(f"FAIL {name} expected_rankings.after must differ from before")
                    failures += 1
                else:
                    print(
                        f"PASS {name} rankings before={before} after={after} "
                        "(unchanged; no adders expected - abstention)"
                    )
            else:
                print(
                    f"PASS {name} rankings before={before} after={after} (differ)"
                )
            # Both rankings must cover exactly the scenario's bids: same
            # multiset, no duplicates, one entry per distinct doc.
            n_docs = len({t["doc"] for t in scen["traps"]})
            for label, order in (("before", before), ("after", after)):
                if len(order) != len(set(order)) or len(order) != n_docs:
                    print(
                        f"FAIL {name} expected_rankings.{label} must list each "
                        f"of the {n_docs} scenario bid(s) exactly once, got {order}"
                    )
                    failures += 1
                else:
                    print(
                        f"PASS {name} rankings.{label} lists each scenario bid exactly once"
                    )
            if sorted(before) != sorted(after):
                print(f"FAIL {name} rankings before/after cover different bids")
                failures += 1

    if failures:
        print(f"RESULT: {failures} failure(s)")
        return 1
    print("RESULT: all keyed quotes verify")
    return 0


if __name__ == "__main__":
    sys.exit(main())
