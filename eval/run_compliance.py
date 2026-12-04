"""Score the compliance checker on scenario S2 against its answer key.

Run: python -m eval.run_compliance   (calls the configured model)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from agents.compliance.checker import check_submittal
from agents.compliance.deps import Deps
from common.verify import normalize, verify

ROOT = Path(__file__).resolve().parents[1]


def _overlaps(evidence: dict | None, quote: str) -> bool:
    if not evidence:
        return False
    a, b = normalize(evidence["quote"]), normalize(quote)
    return a in b or b in a


def trap_caught(trap: dict, result: dict) -> bool:
    if trap["expected"] == "contradiction":
        return any(_overlaps(e, trap["quote"]) for c in result["contradictions"] for e in c["evidence"])
    specs = {q["req_id"]: normalize(q["spec_evidence"]["quote"] + " " + q["text"]) for q in result["requirements"]}
    for r in result["results"]:
        if r["verdict"] != trap["expected"] or (trap.get("blocking") and not r["blocking"]):
            continue
        if "spec_quote" in trap and normalize(trap["spec_quote"]) not in specs[r["req_id"]]:
            continue
        if "quote" not in trap or _overlaps(r["submittal_evidence"], trap["quote"]):
            return True
    return False


def main() -> int:
    key = json.loads((ROOT / "eval/answer_keys/s2_compliance.json").read_text(encoding="utf-8"))
    deps = Deps(str(ROOT / key["project"]), job_id="eval-s2")
    caught = bad_citations = 0
    cost = seconds = 0.0
    for doc in sorted({t["doc"] for t in key["traps"]}):
        envelope = check_submittal(deps, key["spec"], f"submittals/{doc}")
        cost += envelope.run_meta.cost_usd
        seconds += envelope.run_meta.latency_s
        bad_citations += sum(
            not verify(e, deps.store).verified for f in envelope.findings for e in f.evidence
        )
        print(f"\n{doc}: {envelope.result['summary']}")
        for trap in (t for t in key["traps"] if t["doc"] == doc):
            ok = trap_caught(trap, envelope.result)
            caught += ok
            print(f"  {trap['id']:5} {'caught' if ok else 'MISSED'}  expected {trap['expected']}")
        for f in envelope.findings:
            print(f"    - {f.summary}")
    print(f"\nTraps caught: {caught}/{len(key['traps'])}; unverified citations in output: {bad_citations}")
    print(f"Model cost ${cost:.4f}, wall time {seconds:.1f}s")
    return 0 if caught == len(key["traps"]) and not bad_citations else 1


if __name__ == "__main__":
    sys.exit(main())
