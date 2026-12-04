"""PO and schedule records, read from CSV."""
from __future__ import annotations

import csv
from pathlib import Path

from .clock import day

PO_REQUIRED = ("po_id", "item", "vendor", "promised_ship_date", "need_by")


def load_pos(path: Path) -> dict[str, dict]:
    """po_id -> row; `line` keeps the verbatim CSV line for citation."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    rows = [line for line in lines[1:] if line.strip()]
    pos: dict[str, dict] = {}
    for line, values in zip(rows, csv.reader(rows)):
        row = dict(zip(next(csv.reader(lines[:1])), values))
        missing = [k for k in PO_REQUIRED if not row.get(k)]
        if missing:
            raise ValueError(f"{path.name}: row is missing {missing}: {line}")
        day(row["promised_ship_date"]), day(row["need_by"])
        if row["po_id"] in pos:
            raise ValueError(f"{path.name}: duplicate PO {row['po_id']}")
        row["transit_days"] = int(row.get("transit_days") or 0)
        row["line"] = line
        pos[row["po_id"]] = row
    if not pos:
        raise ValueError(f"{path.name}: no purchase orders")
    return pos


def load_milestones(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        out = {}
        for row in csv.DictReader(fh):
            row["depends_on"] = [d.strip() for d in (row.get("depends_on") or "").split(";") if d.strip()]
            day(row["start"]), day(row["end"])
            out[row["milestone"]] = row
        return out
