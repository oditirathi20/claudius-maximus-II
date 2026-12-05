"""Bid Leveler baseline checklists.

``switchgear.data`` / ``chiller.data`` are the raw YAML lists (kept for the
current MCP placeholder). New code should call :func:`load_rows` or
:func:`load_checklist`, which validate the YAML and return domain models.
"""
from .chiller import data as chiller_data
from .loader import (
    ChecklistConfigError,
    available_equipment_types,
    baseline_path,
    load_baseline,
    load_checklist,
    load_rows,
)
from .switchgear import data as switchgear_data

__all__ = [
    "ChecklistConfigError",
    "available_equipment_types",
    "baseline_path",
    "chiller_data",
    "load_baseline",
    "load_checklist",
    "load_rows",
    "switchgear_data",
]
