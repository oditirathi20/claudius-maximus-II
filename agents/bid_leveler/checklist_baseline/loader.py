"""Load and validate baseline checklist YAML.

A baseline file is a YAML list of rows. Each row must contain at least an `id`
(e.g. ``r-001``), a human ``label`` and a boolean ``required``. Optional keys
are ``aliases`` (other names vendors use), ``category``, ``requirement_type``
and ``source`` (baseline rows are always ``baseline``).

The loader is deliberately strict: a typo in a YAML key, a duplicate row id, a
blank label or a non-boolean ``required`` is an error, not something that
silently changes the checklist a bid is compared against. T100/T101 rewrite the
YAML contents; this module fixes the contract those files must satisfy.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from agents.bid_leveler.ids import checklist_id
from agents.bid_leveler.models import Checklist, ChecklistRow

BASE_DIR = Path(__file__).resolve().parent

REQUIRED_KEYS = ("id", "label", "required")
OPTIONAL_KEYS = ("aliases", "category", "requirement_type", "source")
ALLOWED_KEYS = frozenset(REQUIRED_KEYS + OPTIONAL_KEYS)


class ChecklistConfigError(ValueError):
    """A baseline checklist YAML file is missing or invalid."""


def available_equipment_types() -> list[str]:
    """Equipment types with a baseline file, sorted for stable output."""
    return sorted(path.stem for path in BASE_DIR.glob("*.yaml"))


def baseline_path(equipment_type: str) -> Path:
    """Path to an equipment type's YAML, rejecting unsafe or unknown names."""
    if not equipment_type or "/" in equipment_type or "\\" in equipment_type:
        raise ChecklistConfigError(f"invalid equipment_type: {equipment_type!r}")
    path = BASE_DIR / f"{equipment_type}.yaml"
    if not path.is_file():
        raise ChecklistConfigError(
            f"no baseline checklist for equipment_type {equipment_type!r} "
            f"(available: {', '.join(available_equipment_types()) or 'none'})"
        )
    return path


def _text(row: dict[str, Any], key: str, index: int, path: Path) -> str:
    value = row[key]
    if not isinstance(value, str) or not value.strip():
        raise ChecklistConfigError(
            f"{path.name}: row {index} has an empty or non-string {key!r}"
        )
    return value.strip()


def _validate_row(row: Any, index: int, path: Path) -> dict[str, Any]:
    where = f"{path.name}: row {index}"
    if not isinstance(row, dict):
        raise ChecklistConfigError(f"{where} must be a mapping, got {type(row).__name__}")

    unknown = set(row) - ALLOWED_KEYS
    if unknown:
        raise ChecklistConfigError(f"{where} has unknown key(s): {sorted(unknown)}")
    missing = [key for key in REQUIRED_KEYS if key not in row]
    if missing:
        raise ChecklistConfigError(f"{where} is missing key(s): {missing}")

    row_id = _text(row, "id", index, path)
    label = _text(row, "label", index, path)
    if not isinstance(row["required"], bool):
        raise ChecklistConfigError(f"{where} 'required' must be a boolean")

    aliases = row.get("aliases", [])
    if not isinstance(aliases, list) or not all(
        isinstance(alias, str) and alias.strip() for alias in aliases
    ):
        raise ChecklistConfigError(f"{where} 'aliases' must be a list of non-empty strings")

    source = row.get("source", "baseline")
    if source != "baseline":
        raise ChecklistConfigError(
            f"{where} 'source' must be 'baseline' (spec rows are added later)"
        )

    cleaned: dict[str, Any] = {
        "row_id": row_id,
        "label": label,
        "required": row["required"],
        "source": "baseline",
        "aliases": [alias.strip() for alias in aliases],
    }
    for key in ("category", "requirement_type"):
        if key in row and row[key] is not None:
            if not isinstance(row[key], str) or not row[key].strip():
                raise ChecklistConfigError(f"{where} {key!r} must be a non-empty string")
            cleaned[key] = row[key].strip()
    return cleaned


def load_rows(equipment_type: str) -> list[ChecklistRow]:
    """Parse and validate a baseline file into domain rows."""
    path = baseline_path(equipment_type)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ChecklistConfigError(f"cannot read {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ChecklistConfigError(f"{path.name} is not valid YAML: {exc}") from exc

    if raw is None:
        raise ChecklistConfigError(f"{path.name} is empty")
    if not isinstance(raw, list):
        raise ChecklistConfigError(f"{path.name} must be a YAML list of rows")
    if not raw:
        raise ChecklistConfigError(f"{path.name} has no rows")

    cleaned = [_validate_row(row, index, path) for index, row in enumerate(raw, start=1)]
    seen: set[str] = set()
    duplicates: list[str] = []
    for row in cleaned:
        if row["row_id"] in seen:
            duplicates.append(row["row_id"])
        seen.add(row["row_id"])
    if duplicates:
        raise ChecklistConfigError(
            f"{path.name} has duplicate row id(s): {sorted(set(duplicates))}"
        )
    return [ChecklistRow(**row) for row in cleaned]


def load_baseline(equipment_type: str) -> list[dict[str, Any]]:
    """Parsed baseline rows as plain dicts (legacy-friendly shape)."""
    return [row.model_dump(mode="json") for row in load_rows(equipment_type)]


def load_checklist(job_id: str, equipment_type: str) -> Checklist:
    """Build a persisted-ready Checklist from a baseline file."""
    if not job_id or not job_id.strip():
        raise ChecklistConfigError("job_id is required")
    rows = load_rows(equipment_type)
    return Checklist(
        checklist_id=checklist_id(job_id, equipment_type, rows),
        job_id=job_id,
        equipment_type=equipment_type,
        rows=rows,
    )


__all__ = [
    "ChecklistConfigError",
    "available_equipment_types",
    "baseline_path",
    "load_rows",
    "load_baseline",
    "load_checklist",
]
