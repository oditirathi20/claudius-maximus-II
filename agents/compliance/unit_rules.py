"""Deterministic numeric checks: parse numbers and units, normalize
(kW vs kVA with power factor, V, A, kA, Hz, mm vs in), compare against
tolerances. The LLM extracts the value; code decides pass/fail.
Tests: tests/test_unit_rules.py. See docs/compliance_checker.md §4-6.
"""
from __future__ import annotations

import math
import re

from common.verify import normalize

# unit -> (dimension, factor to the dimension's base unit)
_UNITS: dict[str, tuple[str, float]] = {
    "v": ("voltage", 1), "vac": ("voltage", 1), "volt": ("voltage", 1),
    "volts": ("voltage", 1), "kv": ("voltage", 1000),
    "a": ("current", 1), "amp": ("current", 1), "amps": ("current", 1),
    "ampere": ("current", 1), "amperes": ("current", 1), "ka": ("current", 1000),
    "kaic": ("current", 1000),
    "w": ("real_power", 0.001), "kw": ("real_power", 1), "mw": ("real_power", 1000),
    "va": ("apparent_power", 0.001), "kva": ("apparent_power", 1),
    "mva": ("apparent_power", 1000),
    "hz": ("frequency", 1),
    "mm": ("length", 1), "cm": ("length", 10), "m": ("length", 1000),
    "in": ("length", 25.4), "inch": ("length", 25.4), "inches": ("length", 25.4),
    "ft": ("length", 304.8), "feet": ("length", 304.8),
    "month": ("duration_months", 1), "months": ("duration_months", 1),
    "year": ("duration_months", 12), "years": ("duration_months", 12),
    "day": ("duration_days", 1), "days": ("duration_days", 1),
    "week": ("duration_days", 7), "weeks": ("duration_days", 7),
    "kg": ("mass", 1), "lb": ("mass", 0.45359237), "lbs": ("mass", 0.45359237),
    "c": ("temperature_c", 1), "degc": ("temperature_c", 1),
    "%": ("percent", 1), "percent": ("percent", 1),
}
_WORDS = (
    "zero one two three four five six seven eight nine ten eleven twelve"
).split()
_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")


def parse_unit(unit: str | None) -> tuple[str, float] | None:
    """(dimension, factor) for a unit string, or None if not recognised."""
    if not unit:
        return None
    key = unit.strip().lower().replace("°", "deg").replace(".", "")
    parts = key.split()
    if not parts:
        return None
    return _UNITS.get("".join(parts)) or _UNITS.get(parts[0])


def numbers_in(text: str) -> list[float]:
    """Numbers written in text, including 3,000 style and words up to twelve."""
    norm = normalize(text)
    found = [float(m.replace(",", "")) for m in _NUMBER.findall(norm)]
    found += [float(_WORDS.index(w)) for w in re.findall(r"[a-z]+", norm) if w in _WORDS]
    return found


def states_number(text: str, value: float) -> bool:
    """True if the value is literally written in the text (anti-fabrication)."""
    return any(math.isclose(abs(value), n, rel_tol=1e-9) for n in numbers_in(text))


def quantities(text: str) -> list[tuple[float, str]]:
    """(value, unit) pairs where a recognised unit directly follows a number."""
    found = []
    for m in re.finditer(r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)[\s-]*(\u00b0?[A-Za-z%]+)", text):
        if parse_unit(m.group(2)):
            found.append((float(m.group(1).replace(",", "")), m.group(2)))
    return found


def read_offer(quote: str, value: float | None, required_unit: str | None) -> tuple[float, str] | None:
    """Read the offered number and unit from the quote itself, not from the model.

    Uses the unit written after the model's value; if the model gave no usable
    value, the only quantity of a comparable kind. None if neither applies.
    """
    pairs = quantities(quote)
    if value is not None:
        for v, unit in pairs:
            if math.isclose(v, abs(value), rel_tol=1e-9):
                return v, unit
        if states_number(quote, value):
            return None
    wanted = parse_unit(required_unit)
    if wanted is None:
        return None
    power = {"real_power", "apparent_power"}
    same = [
        (v, u) for v, u in pairs
        if parse_unit(u)[0] == wanted[0] or {parse_unit(u)[0], wanted[0]} <= power
    ]
    return same[0] if len(same) == 1 else None


def normalize_power(value: float, unit: str, power_factor: float = 1.0) -> float:
    """Return value in kW (convert kVA with power factor when given)."""
    parsed = parse_unit(unit)
    if parsed is None or parsed[0] not in ("real_power", "apparent_power"):
        raise ValueError(f"not a power unit: {unit!r}")
    if not 0 < power_factor <= 1:
        raise ValueError(f"power factor out of range: {power_factor}")
    base = value * parsed[1]
    return base * power_factor if parsed[0] == "apparent_power" else base


def _passes(op: str, actual: float, low: float, high: float | None, tol: float) -> bool:
    slack = tol + 1e-9 * max(1.0, abs(low))
    if op == "min":
        return actual >= low - slack
    if op == "max":
        return actual <= low + slack
    if op == "equal":
        return abs(actual - low) <= slack
    if op == "range":
        if high is None:
            raise ValueError("range needs an upper value")
        return low - slack <= actual <= high + slack
    raise ValueError(f"unknown operator: {op}")


def compare(
    required: float,
    actual: float,
    unit: str,
    tolerance: float = 0.0,
    operator: str = "min",
    value_max: float | None = None,
) -> bool:
    """Deterministic pass/fail when both values are in the same unit."""
    return _passes(operator, actual, required, value_max, tolerance)


def evaluate(
    operator: str,
    required: float,
    required_unit: str | None,
    actual: float,
    actual_unit: str | None,
    *,
    value_max: float | None = None,
    tolerance: float = 0.0,
    power_factor: float | None = None,
) -> tuple[str, str]:
    """Return (complies|deviates|unclear, explanation). Never guesses units."""
    if operator not in ("min", "max", "equal", "range"):
        return "unclear", f"no numeric rule for operator {operator!r}"
    if operator == "range" and value_max is None:
        return "unclear", "range requirement has no upper value"
    req, act = parse_unit(required_unit), parse_unit(actual_unit)
    if not required_unit and not actual_unit:
        req = act = ("number", 1.0)
    if req is None or act is None:
        return "unclear", f"cannot compare units {required_unit!r} and {actual_unit!r}"

    low = required * req[1]
    high = None if value_max is None else value_max * req[1]
    tol = tolerance * req[1]
    value = actual * act[1]
    shown = f"{actual:g} {actual_unit or ''}".strip()
    wanted = f"{operator} {required:g}" + (f"-{value_max:g}" if operator == "range" else "")
    wanted = f"{wanted} {required_unit or ''}".strip()

    if req[0] != act[0]:
        power = {"real_power", "apparent_power"}
        if {req[0], act[0]} != power:
            return "unclear", f"unit mismatch: required {wanted}, offered {shown}"
        if power_factor is not None and 0 < power_factor <= 1:
            value = value * power_factor if req[0] == "real_power" else value / power_factor
            shown += f" at power factor {power_factor:g} = {value:g} " + (
                "kW" if req[0] == "real_power" else "kVA"
            )
        else:
            # Without a power factor only the bound kW <= kVA is known.
            if req[0] == "real_power" and operator == "min" and value < low and not _passes(operator, value, low, high, tol):
                return "deviates", f"{shown} cannot supply required {wanted} (kW never exceeds kVA)"
            if req[0] == "apparent_power" and operator == "min" and _passes(operator, value, low, high, tol):
                return "complies", f"{shown} implies at least that many kVA; required {wanted}"
            return "unclear", f"kW/kVA basis differs and no power factor: required {wanted}, offered {shown}"

    ok = _passes(operator, value, low, high, tol)
    return ("complies" if ok else "deviates"), f"required {wanted}; offered {shown}"
