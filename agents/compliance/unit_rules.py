"""Deterministic numeric checks: parse numbers and units, normalize
(kW vs kVA with power factor, V, A, kA, Hz, mm vs in), compare against
tolerances. The LLM extracts the value; code decides pass/fail.
Tests: tests/test_unit_rules.py. See docs/compliance_checker.md §4-6.
"""
from __future__ import annotations


def normalize_power(value: float, unit: str, power_factor: float = 1.0) -> float:
    """Return value in kW (convert kVA with power factor when given)."""
    raise NotImplementedError


def compare(required: float, actual: float, unit: str, tolerance: float = 0.0) -> bool:
    """Deterministic pass/fail for a numeric requirement."""
    raise NotImplementedError
