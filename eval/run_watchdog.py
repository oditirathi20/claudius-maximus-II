"""Replay scenarios S3 and S10 and score them against their answer keys.

Run: python -m eval.run_watchdog   (no model calls)
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from agents.watchdog.clock import day
from agents.watchdog.service import Watchdog
from common.verify import verify

ROOT = Path(__file__).resolve().parents[1]


def replay(key: dict, state_dir: Path) -> tuple[Watchdog, str]:
    dog = Watchdog(str(ROOT / "data/project_alpha"), str(state_dir / "wd.db"), str(state_dir / "log.jsonl"))
    job = f"eval-{key['scenario']}"
    start = dog.load_scenario(job, key["events"])["now"]
    dog.advance_clock(job, (day(key["run_until"]) - day(start)).days)
    return dog, job


def score(key: dict, dog: Watchdog, job: str) -> list[str]:
    """Return a list of mismatches (empty means pass)."""
    problems = []
    envelope = dog.envelope(job)
    if "expected_actions" in key:
        fields = ("date", "po", "step", "status")
        got = sorted((m["sim_date"], m["po"], m["step"], m["status"]) for m in envelope.result["outbox"])
        want = sorted(tuple(a[f] for f in fields) for a in key["expected_actions"])
        if got != want:
            problems.append(f"actions differ\n  got:  {got}\n  want: {want}")
    for po, spare in key["expected_slack"].items():
        found = {r["slack_days"] for r in envelope.result["risks"] if r["po"] == po}
        if found != {spare}:
            problems.append(f"{po} slack {found}, expected {spare}")
    if "expected_shifts" in key:
        moves = {m["milestone"]: m["shift_days"] for r in envelope.result["risks"] for m in r["milestones_moved"]}
        if moves != key["expected_shifts"]:
            problems.append(f"milestone shifts {moves}, expected {key['expected_shifts']}")
    for po in key.get("pos_without_risk", []):
        if any(r["po"] == po for r in envelope.result["risks"]):
            problems.append(f"{po} should have no risk")
    data = dog._job(job)
    from agents.watchdog.service import Records

    store = Records(data["data"]["pos"], data["data"]["header"], dog._visible(job, data["now"]))
    bad = sum(not verify(e, store).verified for f in envelope.findings for e in f.evidence)
    if bad:
        problems.append(f"{bad} unverified citations in output")
    return problems


def main() -> int:
    failed = 0
    for name in ("s3_watchdog", "s10_watchdog"):
        key = json.loads((ROOT / f"eval/answer_keys/{name}.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            dog, job = replay(key, Path(tmp))
            problems = score(key, dog, job)
            if "-v" in sys.argv:
                print(dog.log.timeline(job))
            dog.box.store.close()
        print(f"{key['scenario']}: {'PASS' if not problems else 'FAIL'}")
        for p in problems:
            print(f"  {p}")
        failed += bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
