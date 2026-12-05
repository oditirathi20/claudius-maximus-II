"""Running the Conductor from the web page.

The Conductor runs as a separate process (the same command line a person uses),
so a decision made here continues the job without a manual resume.
"""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GOAL = "Award the 480 V switchgear package for Project Alpha by 2027-03-15 within budget 1200000"
_process: subprocess.Popen | None = None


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


def log_tail(limit: int = 2000) -> str:
    path = log_path()
    return path.read_text(encoding="utf-8", errors="replace")[-limit:] if path.exists() else ""


def last_failed() -> bool:
    return _process is not None and _process.poll() not in (None, 0)
