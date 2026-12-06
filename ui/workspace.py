"""Projects in the web page: their documents, settings and running analysis.

Each project lives in .state/workspaces/<id>/ with its own documents and
database. The sample project is a copy of data/project_alpha, so nothing in
the repository is ever changed from the browser.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

from common.docstore import DocStore
from common.store import Store

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("spec", "bids", "submittals", "po_schedule", "events")
DOC_TYPES = (".pdf", ".txt")
MAX_BIDS = 5
EQUIPMENT = {"switchgear": "480 V switchgear", "chiller": "chiller"}
SAMPLE = "sample"

_processes: dict[str, subprocess.Popen] = {}
_started: dict[str, float] = {}


def base() -> Path:
    return Path(os.getenv("KAYA_WORKSPACES", str(ROOT / ".state" / "workspaces")))


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:30]


class Workspace:
    def __init__(self, ident: str) -> None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", ident):
            raise ValueError("unknown project")
        self.id = ident
        self.path = base() / ident
        self.project = self.path / "project"
        if not (self.path / "settings.json").is_file():
            raise KeyError(f"no such project: {ident}")

    # ------------------------------------------------------------ settings

    @property
    def settings(self) -> dict:
        return json.loads((self.path / "settings.json").read_text(encoding="utf-8"))

    def save(self, **changes) -> None:
        data = {**self.settings, **changes}
        tmp = self.path / "settings.tmp"
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, self.path / "settings.json")

    @property
    def db(self) -> str:
        return str(self.path / "kaya.db")

    @property
    def actions_log(self) -> str:
        return str(self.path / "actions.jsonl")

    # ----------------------------------------------------------- documents

    def files(self, folder: str, types: tuple[str, ...] = DOC_TYPES) -> list[Path]:
        directory = self.project / folder
        if not directory.is_dir():
            return []
        return sorted(p for p in directory.iterdir() if p.suffix.lower() in types)

    def bids(self) -> list[str]:
        return [p.stem for p in self.files("bids")]

    def datasheet(self, bid: str) -> Path | None:
        letter = bid.replace("bid", "", 1).lower()
        return next((p for p in self.files("submittals") if p.stem.lower().replace("sub", "", 1) == letter), None)

    def find(self, name: str) -> Path:
        for folder in FOLDERS:
            path = self.project / folder / Path(name).name
            if path.is_file():
                return path
        raise KeyError(f"no such document: {name}")

    def vendor(self, bid: str) -> str:
        """The vendor's name: as typed, else from the file name, else from the bid's first page."""
        named = self.settings.get("vendors", {}).get(bid)
        if named:
            return named
        try:
            store = DocStore(str(self.project))
            doc = store.ingest(str(next(p for p in self.files("bids") if p.stem == bid)))
            lines = [x.strip() for x in store.get_page(doc, 1).splitlines() if x.strip()]
        except Exception:
            return bid
        return guess_vendor(lines) or bid

    def add_document(self, kind: str, filename: str, content: bytes, bid: str = "", vendor: str = "") -> Path:
        suffix = Path(filename).suffix.lower()
        allowed = (".csv",) if kind in ("pos", "schedule") else DOC_TYPES
        if suffix not in allowed:
            raise ValueError(f"please choose a {' or '.join(allowed)} file")
        if not content:
            raise ValueError("the file is empty")
        if suffix == ".pdf" and not content.startswith(b"%PDF"):
            raise ValueError("that file is not a real PDF")
        if kind == "spec":
            for old in self.files("spec"):
                old.unlink()
            target = self.project / "spec" / f"spec{suffix}"
        elif kind == "bid":
            used = set(self.bids())
            if len(used) >= MAX_BIDS:
                raise ValueError(f"at most {MAX_BIDS} bids can be compared")
            letter = next(c for c in "ABCDE" if f"bid{c}" not in used)
            bid = f"bid{letter}"
            target = self.project / "bids" / f"{bid}{suffix}"
        elif kind == "datasheet":
            if bid not in self.bids():
                raise ValueError("choose which vendor this data sheet belongs to")
            old = self.datasheet(bid)
            if old:
                old.unlink()
            target = self.project / "submittals" / f"sub{bid[3:]}{suffix}"
        elif kind in ("pos", "schedule"):
            target = self.project / "po_schedule" / f"{kind}.csv"
        else:
            raise ValueError("unknown document type")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        if suffix in DOC_TYPES:
            try:
                store = DocStore(str(self.project))
                doc = store.ingest(str(target))
                if len(store.empty_pages(doc)) == store.page_count(doc):
                    raise ValueError("no readable text in it (a scanned image cannot be read yet)")
            except Exception as exc:
                target.unlink(missing_ok=True)
                raise ValueError(f"could not read {filename}: {exc}") from exc
        if kind == "bid":
            names = {**self.settings.get("vendors", {})}
            names.pop(bid, None)
            chosen = vendor.strip()[:60] or name_from_filename(filename)
            if chosen:
                names[bid] = chosen
            self.save(vendors=names)
        return target

    def price_of(self, bid: str) -> float | None:
        """The bid's total price as the code reads it, or None."""
        from agents.bid_leveler.commercial import extract_commercial

        try:
            store = DocStore(str(self.project))
            doc = store.ingest(str(next(p for p in self.files("bids") if p.stem == bid)))
            value = extract_commercial(doc, store, date.today()).price.value
            return float(value) if isinstance(value, (int, float)) else None
        except Exception:
            return None

    def unpriced_bids(self) -> list[str]:
        return [b for b in self.bids() if self.price_of(b) is None]

    def remove_document(self, name: str) -> None:
        path = self.find(name)
        if path.parent.name == "bids":
            sheet = self.datasheet(path.stem)
            if sheet:
                sheet.unlink()
        path.unlink()

    # ------------------------------------------------------------ analysis

    def running(self) -> bool:
        process = _processes.get(self.id)
        return process is not None and process.poll() is None

    def failed(self) -> bool:
        process = _processes.get(self.id)
        return process is not None and process.poll() not in (None, 0)

    def seconds(self) -> int:
        return int(time.monotonic() - _started.get(self.id, time.monotonic()))

    def log_tail(self, limit: int = 2500) -> str:
        path = self.path / "conductor.log"
        return path.read_text(encoding="utf-8", errors="replace")[-limit:] if path.exists() else ""

    def env(self) -> dict:
        env = dict(
            os.environ, CONDUCTOR_DB=self.db, KAYA_DB_PATH=self.db, KAYA_LOG_PATH=self.actions_log,
            KAYA_PROJECT_DIR=str(self.project), KAYA_REPORTS_DIR=str(self.path / "compliance"),
            PYTHONIOENCODING="utf-8",
        )
        env["KAYA_AS_OF"] = self.settings.get("as_of") or date.today().isoformat()
        return env

    def start(self, *args: str) -> None:
        """Run one Conductor command in the background for this project."""
        if self.running():
            raise RuntimeError("an analysis is already running for this project: watch it or press Stop")
        with (self.path / "conductor.log").open("w", encoding="utf-8") as out:
            _processes[self.id] = subprocess.Popen(
                [sys.executable, "-W", "ignore", "-m", "conductor.main", *args],
                cwd=ROOT, env=self.env(), stdout=out, stderr=subprocess.STDOUT,
            )
        _started[self.id] = time.monotonic()

    def stop(self) -> None:
        process = _processes.pop(self.id, None)
        if process is None or process.poll() is not None:
            return
        if os.name == "nt":  # also stop the specialist servers it started
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
        else:
            process.kill()
        process.wait(timeout=20)

    def new_run(self, goal: str) -> None:
        if self.running():
            raise RuntimeError("an analysis is already running for this project: watch it or press Stop")
        if not self.files("spec"):
            raise ValueError("add a specification first (left side)")
        if not self.bids():
            raise ValueError("add at least one bid first (left side)")
        left_out = self.unpriced_bids()
        if len(left_out) == len(self.bids()):
            raise ValueError("None of your bids has a readable total price, so there is nothing to compare. A bid needs a line such as 'TOTAL: 1,234,567' or a price table.")
        current = Path(self.db)
        if current.exists():
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            current.rename(current.with_name(f"kaya-{stamp}.db"))
        self.save(chosen=None, delivery_job=None)
        self.start("run", goal, "--project-dir", str(self.project))

    def store(self) -> Store | None:
        return Store(self.db) if Path(self.db).exists() else None


# --------------------------------------------------------------- vendor names

_COMPANY = re.compile(r"(?i)\b(pvt|ltd|limited|inc|corp|corporation|llc|llp|gmbh|co|company|industries|systems|engineering|technologies|electric\w*|power|group)\b")


def clean_name(text: str) -> str:
    text = re.sub(r"[^\x20-\x7e]", " ", text)
    return " ".join(text.split())[:60]


def name_from_filename(filename: str) -> str:
    """'Bid 01 Apex Thermal Engineering Pvt. Ltd..pdf' becomes 'Apex Thermal Engineering Pvt. Ltd.'"""
    stem = re.sub(r"\.[A-Za-z0-9]{2,4}$", "", filename)
    stem = re.sub(r"(?i)^\s*(bid|quote|quotation|offer|proposal|tender)[\s_\-]*(no\.?|number)?[\s_\-]*\d*[\s_\-]*", "", stem)
    stem = clean_name(stem.replace("_", " ")).strip(" -.")
    words = stem.split()
    return stem if len(words) >= 2 or _COMPANY.search(stem) else ""


def guess_vendor(lines: list[str]) -> str:
    """The first line near the top of a bid that reads like a company name, else its first line."""
    for line in lines[:15]:
        if _COMPANY.search(line) and len(line) <= 70 and not re.search(r"(?i)package|reference|spec|bid ref|date", line):
            return clean_name(line.title() if line.isupper() else line)
    first = lines[0] if lines else ""
    first = first.split("|")[0]
    return clean_name(first.title() if first.isupper() else first)


# ------------------------------------------------------------ friendly errors

_FRIENDLY = [
    (r"OPENAI_API_KEY|AuthenticationError|Incorrect API key|invalid_api_key|status.?code.?401",
     "The OpenAI key is missing or not accepted. Put a valid OPENAI_API_KEY in the .env file, then restart the page."),
    (r"insufficient_quota|exceeded your current quota|RateLimit|status.?code.?429",
     "OpenAI refused the request (quota or rate limit). Check your OpenAI billing, wait a minute, then run again."),
    (r"timed? ?out|timeout|ConnectionError|Connection error|getaddrinfo",
     "The model could not be reached (slow or no internet). Check your connection and run again."),
    (r"total price|readable total price",
     "At least one bid has no readable total price. A bid needs a line such as 'TOTAL: 1,234,567' or a price table."),
    (r"no verifiable requirements",
     "The specification has no requirements the system could read. It looks for sentences such as 'The equipment shall be rated 4000 A.'"),
    (r"no readable text|scanned",
     "A document has no readable text (it may be a scanned image). Upload a text-based PDF instead."),
    (r"document not found|No such file|FileNotFound",
     "A document went missing from the project. Re-upload it on the left."),
]


def friendly(text: str) -> str:
    """A plain-words reason for a technical failure. Never empty."""
    import re as _re

    for pattern, message in _FRIENDLY:
        if _re.search(pattern, text, _re.IGNORECASE):
            return message
    return "Something went wrong while analysing these documents. Check that the specification and bids are readable text, then run again."


def last_error_line(log: str) -> str:
    """The most informative line of a failed command's output."""
    import re as _re

    lines = [x.strip() for x in log.splitlines() if x.strip()]
    hits = [x for x in lines if _re.search(r"(Error|Exception|failed|why:)", x)]
    return (hits or lines or ["no details recorded"])[-1][:300]


# ---------------------------------------------------------------- projects


def _create(ident: str, settings: dict) -> Workspace:
    path = base() / ident
    for folder in FOLDERS:
        (path / "project" / folder).mkdir(parents=True, exist_ok=True)
    (path / "settings.json").write_text(json.dumps(settings, indent=1), encoding="utf-8")
    return Workspace(ident)


def ensure_sample() -> Workspace:
    if (base() / SAMPLE / "settings.json").is_file():
        return Workspace(SAMPLE)
    ws = _create(SAMPLE, {
        "name": "Sample: data-center switchgear", "equipment": "switchgear", "need_by": "2027-03-15",
        "budget": 1200000, "as_of": "2027-01-20",
    })
    source = ROOT / "data" / "project_alpha"
    listing = source / "bids" / "package.txt"
    names = listing.read_text(encoding="utf-8").split() if listing.is_file() else []
    for folder in FOLDERS:
        for file in sorted((source / folder).glob("*")):
            if file.is_file() and file.name != "package.txt" and not (folder == "bids" and names and file.name not in names):
                shutil.copy(file, ws.project / folder / file.name)
    return ws


def create(name: str, equipment: str) -> Workspace:
    name = name.strip()[:60]
    ident = slug(name)
    if not ident:
        raise ValueError("give the project a name")
    if equipment not in EQUIPMENT:
        raise ValueError("unknown equipment type")
    n, unique = 2, ident
    while (base() / unique).exists():
        unique, n = f"{ident}-{n}", n + 1
    return _create(unique, {"name": name, "equipment": equipment, "need_by": "", "budget": None, "as_of": ""})


def all_projects() -> list[Workspace]:
    ensure_sample()
    return [Workspace(p.name) for p in sorted(base().iterdir()) if (p / "settings.json").is_file()]


# ------------------------------------------------------------------- goals

_MONTHS = {m: n for n, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def read_date(text: str) -> str | None:
    found = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if found:
        return found.group(1)
    found = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\s+(\d{4})\b", text)
    if found and found.group(2)[:3].lower() in _MONTHS:
        try:
            return date(int(found.group(3)), _MONTHS[found.group(2)[:3].lower()], int(found.group(1))).isoformat()
        except ValueError:
            return None
    return None


def read_budget(text: str) -> float | None:
    found = re.search(r"budget[^\d]{0,12}([\d][\d,\.]*)\s*(million|m\b|k\b)?", text, re.IGNORECASE)
    if not found:
        return None
    value = float(found.group(1).replace(",", "").rstrip("."))
    unit = (found.group(2) or "").lower()
    return value * (1_000_000 if unit.startswith("m") else 1000 if unit == "k" else 1)


def goal_text(ws: Workspace, typed: str = "") -> str:
    """The Conductor's goal, from what was typed plus the project settings."""
    settings = ws.settings
    need_by = read_date(typed) or settings.get("need_by")
    budget = read_budget(typed) or settings.get("budget")
    if not need_by:
        raise ValueError("when is the equipment needed? Add a date such as 2027-03-15")
    date.fromisoformat(need_by)
    ws.save(need_by=need_by, budget=budget)
    text = f"Award the {EQUIPMENT[settings['equipment']]} package for Project {ws.id} by {need_by}"
    return text + (f" within budget {budget:.0f}" if budget else "")
