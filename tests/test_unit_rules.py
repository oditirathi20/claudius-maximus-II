"""Tests for deterministic unit rules: kW/kVA, V/A/kA, tolerances,
ranges, imperial vs metric (docs/compliance_checker.md §6-8)."""
import pytest

from agents.compliance.unit_rules import compare, evaluate, normalize_power, states_number


def test_kw_vs_kva() -> None:
    assert normalize_power(2500, "kVA", 0.8) == pytest.approx(2000)
    assert evaluate("min", 2500, "kW", 2500, "kVA", power_factor=0.8)[0] == "deviates"
    assert evaluate("min", 2500, "kW", 2500, "kVA")[0] == "unclear"
    assert evaluate("min", 2500, "kW", 2000, "kVA")[0] == "deviates"
    assert evaluate("min", 2000, "kVA", 2500, "kW")[0] == "complies"


def test_voltage_current_units() -> None:
    assert evaluate("min", 600, "V", 0.635, "kV")[0] == "complies"
    assert evaluate("min", 65, "kA", 50000, "A")[0] == "deviates"
    assert evaluate("min", 4000, "A", 4000, "volts")[0] == "unclear"
    assert evaluate("min", 4000, "A", 4000, "furlongs")[0] == "unclear"
    assert evaluate("min", 4000, "A", 4000, None)[0] == "unclear"


def test_tolerance_and_ranges() -> None:
    assert evaluate("max", 72, "in", 1829, "mm")[0] == "deviates"
    assert evaluate("max", 72, "in", 1524, "mm")[0] == "complies"
    assert evaluate("equal", 60, "Hz", 50, "Hz")[0] == "deviates"
    assert evaluate("equal", 480, "V", 478, "V", tolerance=5)[0] == "complies"
    assert evaluate("range", 10, "C", 30, "C", value_max=40)[0] == "complies"
    assert evaluate("range", 10, "C", 30, "C")[0] == "unclear"
    assert evaluate("min", 2, "years", 24, "months")[0] == "complies"
    assert compare(4000, 3200, "A") is False


def test_states_number() -> None:
    assert states_number("rated 4,000 A", 4000)
    assert states_number("warranty of two years", 2)
    assert not states_number("rated 4000 A", 400)
