"""Run the scored scenarios and write eval/report.md.

Run: python -m eval.run_all   (S1, S2, S6, S8, S9 call the model; S3, S10 do not)
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

from dotenv import load_dotenv

from agents.bid_leveler import mcp_server as bids
from agents.compliance.checker import check_submittal
from agents.compliance.deps import Deps
from common.costs import CostTracker
from common.verify import normalize
from eval.run_compliance import trap_caught
from eval.run_watchdog import replay, score

ROOT = Path(__file__).resolve().parents[1]


def _load(path: str) -> dict:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def _hit(result: dict, trap: dict) -> bool:
    quotes = [(e["doc_id"], e["quote"]) for f in result["findings"] for e in f["evidence"]]
    quotes += [
        (e["doc_id"], e["quote"]) for m in result["matrix"].values() for row in m.values()
        if row["status"] != "included" for e in row["evidence"] if e["quote"]
    ]
    want = normalize(trap["quote"])
    for doc, quote in quotes:
        got = normalize(quote)
        if doc == trap["doc"] and (want in got or got in want or len(set(want.split()) & set(got.split())) >= 4):
            return True
    return False


def bid_scenario(name: str, project: str, key: dict, files: list[str], spec: str, kind: str, need_by: str) -> str:
    os.environ["KAYA_PROJECT_DIR"] = str(ROOT / project)
    result = bids.level_bids(f"eval-{name.lower()}", files, [spec], kind, need_by)
    traps = [t for t in key["traps"] if any(f.endswith(t["doc"]) for f in files)]
    missed = [t["id"] for t in traps if not _hit(result, t)]
    note = f"{len(traps) - len(missed)}/{len(traps)} traps" + (f", missed {', '.join(missed)}" if missed else "")
    expected = (key.get("expected_rankings") or {}).get("after")
    if expected:
        got = [b.replace("bid", "") for b in result["ranking_after"]]
        note += f"; ranking after leveling {'-'.join(got)}, key {'-'.join(expected)}: " + ("match" if got == expected else "NO MATCH")
    return f"| {name} bid leveling | {note} |"


def main() -> int:
    load_dotenv()
    os.environ.setdefault("KAYA_AS_OF", "2027-01-20")
    started = time.monotonic()
    before = len(CostTracker().entries())
    rows: list[str] = []
    alpha = _load("data/project_alpha/answer_key.json")["scenarios"]
    beta = _load("data/project_beta/answer_key.json")
    beta = beta.get("scenarios", beta)
    beta = beta.get("S8", beta)
    three = [f"bids/bid{x}.pdf" for x in "ABC"]

    def attempt(label, fn):
        try:
            rows.append(fn())
        except Exception as exc:  # report the failure, keep scoring
            rows.append(f"| {label} | ERROR {type(exc).__name__}: {str(exc)[:150]} |")
        print(rows[-1])

    spec = "spec/26_13_00_switchgear.pdf"
    attempt("S1", lambda: bid_scenario("S1", "data/project_alpha", alpha["S1"], three, spec, "switchgear", "2027-03-15"))

    def s2():
        key = _load("eval/answer_keys/s2_compliance.json")
        deps = Deps(str(ROOT / key["project"]), "eval-s2")
        missed = []
        for doc in sorted({t["doc"] for t in key["traps"]}):
            report = check_submittal(deps, key["spec"], f"submittals/{doc}").result
            missed += [t["id"] for t in key["traps"] if t["doc"] == doc and not trap_caught(t, report)]
        total = len(key["traps"])
        return f"| S2 compliance | {total - len(missed)}/{total} traps" + (f", missed {', '.join(missed)}" if missed else "") + " |"

    attempt("S2", s2)

    def watch(name, file):
        def run():
            key = _load(f"eval/answer_keys/{file}.json")
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                dog, job = replay(key, Path(tmp))
                problems = score(key, dog, job)
                dog.box.store.close()
            return f"| {name} delivery watch | {'pass' if not problems else 'FAIL: ' + '; '.join(problems)} |"
        return run

    attempt("S3", watch("S3", "s3_watchdog"))

    def s6():
        os.environ["KAYA_PROJECT_DIR"] = str(ROOT / "data/project_alpha")
        result = bids.level_bids("eval-s6", ["bids/bid_ambiguous.pdf"], [spec], "switchgear", "2027-03-15")
        matrix = result["matrix"]["bid_ambiguous"]
        unclear = [k for k, v in matrix.items() if v["status"] == "unclear"]
        ok = matrix["r-003"]["status"] == "unclear" and result["recommendation"]["needs_human"]
        questions = len(result["clarification_questions"]["bid_ambiguous"])
        return f"| S6 unclear bid | {'pass' if ok else 'FAIL'}: {len(unclear)} rows unclear, {questions} questions |"

    attempt("S6", s6)
    attempt("S8", lambda: bid_scenario("S8", "data/project_beta", beta, three, "spec/chiller_spec.txt", "chiller", "2027-06-01"))
    attempt("S9", lambda: bid_scenario("S9", "data/project_alpha", alpha["S9"], [f"bids/bid{x}.pdf" for x in "ABCDE"], spec, "switchgear", "2027-03-15"))
    attempt("S10", watch("S10", "s10_watchdog"))

    calls = CostTracker().entries()[before:]
    cost = sum(c["cost_usd"] or 0 for c in calls)
    cached = sum(1 for c in calls if c["cached"])
    text = "\n".join([
        "# Evaluation report", "",
        "Synthetic documents written by us. Several fixes were made after seeing these results,",
        "so they are not unseen-data scores.", "",
        "| Scenario | Result |", "|---|---|", *rows, "",
        f"Wall time {time.monotonic() - started:.0f}s; model calls {len(calls)} ({cached} from cache); cost this run ${cost:.4f}.",
        "S4 (disagreement), S5 (kill and resume) and S7 (fake citation) are checked by the test suite and a manual run.",
    ])
    (ROOT / "eval/report.md").write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
