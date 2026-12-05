"""Durable per-job state for the Bid Leveler.

Layout (default):
    .state/bid_leveler/<job_id>/checklist-<checklist_id>.json
    .state/bid_leveler/<job_id>/maps/<bid_id>.json
    .state/bid_leveler/<job_id>/commercial/<bid_id>.json
    .state/bid_leveler/<job_id>/repriced.json
    .state/bid_leveler/<job_id>/result.json

Writes are atomic (same-directory temp file + os.replace). Loads verify the
job/checklist/bid ids stored inside the file, so a stale or mixed-up path is an
error rather than a silent wrong comparison.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from agents.bid_leveler.models import BidLevelerResult, BidMap, Checklist, RepricedBid

_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class StateError(RuntimeError):
    """Persisted Bid Leveler state is missing, invalid or for another id."""


def root_dir() -> Path:
    return Path(os.getenv("KAYA_BID_STATE_DIR", ".state/bid_leveler"))


def _safe(part: str, what: str) -> str:
    if not part or part in {".", ".."} or not _SAFE.match(part):
        raise StateError(f"unsafe {what} for a state path: {part!r}")
    return part


def job_dir(job_id: str) -> Path:
    return root_dir() / _safe(job_id, "job_id")


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return path


def _read_json(path: Path, what: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise StateError(f"cannot read {what} at {path}: {exc}") from exc
    except ValueError as exc:
        raise StateError(f"{what} at {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise StateError(f"{what} at {path} is not a JSON object")
    return data


def _expect(data: dict[str, Any], key: str, expected: str, what: str) -> None:
    actual = data.get(key)
    if actual != expected:
        raise StateError(f"{what} is for {key}={actual!r}, expected {expected!r}")


def save_checklist(checklist: Checklist) -> Path:
    path = job_dir(checklist.job_id) / f"checklist-{_safe(checklist.checklist_id, 'checklist_id')}.json"
    return _write_json(path, checklist.model_dump(mode="json"))


def load_checklist(job_id: str, checklist_id: str) -> Checklist:
    path = job_dir(job_id) / f"checklist-{_safe(checklist_id, 'checklist_id')}.json"
    data = _read_json(path, "checklist")
    _expect(data, "job_id", job_id, "checklist")
    _expect(data, "checklist_id", checklist_id, "checklist")
    return Checklist.model_validate(data)


def save_map(bid_map: BidMap) -> Path:
    path = job_dir(bid_map.job_id) / "maps" / f"{_safe(bid_map.bid_id, 'bid_id')}.json"
    return _write_json(path, bid_map.model_dump(mode="json"))


def load_map(job_id: str, bid_id: str) -> BidMap:
    path = job_dir(job_id) / "maps" / f"{_safe(bid_id, 'bid_id')}.json"
    data = _read_json(path, "bid map")
    _expect(data, "job_id", job_id, "bid map")
    _expect(data, "bid_id", bid_id, "bid map")
    return BidMap.model_validate(data)


def list_maps(job_id: str) -> list[BidMap]:
    folder = job_dir(job_id) / "maps"
    if not folder.exists():
        return []
    return [
        load_map(job_id, path.stem)
        for path in sorted(folder.glob("*.json"))
        if not path.name.startswith(".")
    ]


def save_commercial(job_id: str, bid_id: str, payload: BaseModel | dict[str, Any]) -> Path:
    path = job_dir(job_id) / "commercial" / f"{_safe(bid_id, 'bid_id')}.json"
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else dict(payload)
    return _write_json(path, data)


def load_commercial(job_id: str, bid_id: str) -> dict[str, Any]:
    path = job_dir(job_id) / "commercial" / f"{_safe(bid_id, 'bid_id')}.json"
    return _read_json(path, "commercial extraction")


def save_repriced(job_id: str, repriced: list[RepricedBid]) -> Path:
    path = job_dir(job_id) / "repriced.json"
    return _write_json(
        path, {"job_id": job_id, "repriced": [item.model_dump(mode="json") for item in repriced]}
    )


def load_repriced(job_id: str) -> list[RepricedBid]:
    path = job_dir(job_id) / "repriced.json"
    data = _read_json(path, "repriced bids")
    _expect(data, "job_id", job_id, "repriced bids")
    return [RepricedBid.model_validate(item) for item in data.get("repriced", [])]


def save_result(job_id: str, result: BidLevelerResult) -> Path:
    path = job_dir(job_id) / "result.json"
    return _write_json(
        path, {"job_id": job_id, "result": result.model_dump(mode="json")}
    )


def load_result(job_id: str) -> BidLevelerResult:
    path = job_dir(job_id) / "result.json"
    data = _read_json(path, "result")
    _expect(data, "job_id", job_id, "result")
    try:
        return BidLevelerResult.model_validate(data.get("result", {}))
    except ValueError as exc:
        raise StateError(f"result at {path} is invalid: {exc}") from exc
