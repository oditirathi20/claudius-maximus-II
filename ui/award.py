"""Award page: run a goal through the Conductor, compare the bids, decide.

The Conductor runs as a separate process (the same command line a person uses),
so a decision made here continues the job without a manual resume.
"""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from html import escape
from pathlib import Path

from common.store import Store

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GOAL = "Award the 480 V switchgear package for Project Alpha by 2027-03-15 within budget 1200000"
_process: subprocess.Popen | None = None


def e(value) -> str:
    return escape(str(value), quote=True)


def db_path() -> str:
    return os.getenv("KAYA_DB_PATH", ".state/kaya.db")


def log_path() -> Path:
    return Path(db_path()).with_suffix(".conductor.log")


def running() -> bool:
    return _process is not None and _process.poll() is None


def start(*args: str) -> None:
    """Run one Conductor command in the background."""
    global _process
    if running():
        raise RuntimeError("the Conductor is still working; wait for it to finish")
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, CONDUCTOR_DB=db_path(), KAYA_DB_PATH=db_path(), PYTHONIOENCODING="utf-8")
    with path.open("w", encoding="utf-8") as out:
        _process = subprocess.Popen(
            [sys.executable, "-W", "ignore", "-m", "conductor.main", *args],
            cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT,
        )


def archive() -> None:
    """Set the current run history aside (nothing is deleted)."""
    if running():
        raise RuntimeError("the Conductor is still working")
    current = Path(db_path())
    if current.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        current.rename(current.with_name(f"{current.stem}-{stamp}{current.suffix}"))


def body(ui) -> str:
    """Page content; `ui` is the app module (shared HTML helpers)."""
    form = (
        f'<form method="post" action="/run"><input name="goal" size="90" value="{e(DEFAULT_GOAL)}"> '
        "<button>Run</button></form>"
        + ui.button("/archive", "Start fresh")
        + '<p class="dim">Calls the configured model. A first run takes a few minutes. '
        "No order is ever placed.</p>"
    )
    parts = [ui.section("Goal", form)]
    if running():
        parts.append(ui.section("Working", "<p>The Conductor is working. This page refreshes itself.</p>", "notice"))
    elif _process is not None and _process.returncode:
        tail = log_path().read_text(encoding="utf-8", errors="replace")[-2000:]
        parts.append(ui.section("The last command failed", f"<pre>{e(tail)}</pre>", "notice"))

    if not Path(db_path()).exists():
        return "".join(parts)
    store = Store(db_path())
    jobs = store.get_jobs()
    if not jobs:
        return "".join(parts)
    job = jobs[-1]
    job_id = job["job_id"]
    out = {s["step_id"]: (store.get_step_output(s["step_id"]) or {}) for s in store.get_steps_by_job(job_id)}
    steps = [[e(s["name"]), ui.tag(s["status"])] for s in store.get_steps_by_job(job_id)]
    parts.append(ui.section(f"Plan for {job_id}: {job['status']}", ui.table(["Step", "Status"], steps, "No steps.")))
    if not running():
        parts.append(ui.approvals_section(ui.watchdog(), ""))

    rec = out.get("step-6-award-recommendation", {}).get("recommendation")
    if rec:
        parts.append(ui.section("Position", f"<p>{e(rec)}</p>"))

    bids = out.get("step-2-bid-leveler", {})
    if bids.get("repriced"):
        by_bid = {r["bid"]: r for r in bids["repriced"]}
        rows = []
        for after, bid in enumerate(bids["ranking_after"], 1):
            r = by_bid[bid]
            adders = "".join(f"<div>{e(a['assumption'])}: +{a['amount']:,.0f}</div>" for a in r["adders"]) or "none"
            rows.append([
                f"<b>{e(bid)}</b>", str(bids["ranking_before"].index(bid) + 1), f"{r['quoted']:,.0f}",
                adders, f"<b>{r['leveled_total']:,.0f}</b>", str(after),
            ])
        parts.append(ui.section(
            "Bid comparison (adders are assumptions, not quoted prices)",
            ui.table(["Bid", "Rank as quoted", "Quoted", "Assumed adders", "Leveled", "Rank leveled"], rows, ""),
        ))

    findings = [f["json"] if isinstance(f.get("json"), dict) else f for f in store.get_findings_by_job(job_id)]
    findings = [f if isinstance(f, dict) else __import__("json").loads(f) for f in findings]
    for title, wanted in (
        ("Conflicts for you to settle", lambda f: f["type"] == "conflict"),
        ("Bid red flags", lambda f: f.get("specialist") == "bid_leveler" and f["type"] != "conflict" and f.get("rank") is None),
        ("Delivery risks after handover", lambda f: f.get("specialist") == "watchdog"),
    ):
        rows = [
            [e(f["summary"]), ui.tag(f["status"]), "".join(ui.evidence_html(x) for x in f.get("evidence", []))]
            for f in findings if wanted(f)
        ]
        parts.append(ui.section(f"{title} ({len(rows)})", ui.table(["Finding", "Status", "Evidence"], rows, "None.")))
    return "".join(parts)
