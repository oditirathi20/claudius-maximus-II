"""Demo tests: pitch deck (8-10 slides) + 5-minute demo script + pre-seeded demo run.

Tests that the demo files contain required information.
"""
from __future__ import annotations

import pytest

from pathlib import Path


def test_pitch_deck_exists():
    """test_pitch_deck_exists checks pitch deck exists."""
    deck = Path("/home/denver/Projects/hackthon/docs/pitch_deck.md")
    assert deck.exists()


def test_pitch_deck_has_slides():
    """test_pitch_deck_has_slides checks pitch deck has 8-10 slides."""
    deck = Path("/home/denver/Projects/hackthon/docs/pitch_deck.md").read_text()
    slides = ["Slide 1", "Slide 2", "Slide 3", "Slide 4", "Slide 5", "Slide 6", "Slide 7", "Slide 8", "Slide 9", "Slide 10"]
    for slide in slides:
        assert slide in deck


def test_demo_script_exists():
    """test_demo_script_exists checks demo script exists."""
    script = Path("/home/denver/Projects/hackthon/docs/demo_script.md")
    assert script.exists()


def test_demo_script_has_minutes():
    """test_demo_script_has_minutes checks demo script has minute sections."""
    script = Path("/home/denver/Projects/hackthon/docs/demo_script.md").read_text()
    assert "Minute 1" in script
    assert "Minute 2" in script
    assert "Minute 3" in script
    assert "Minute 4" in script
    assert "Minute 5" in script


def test_demo_run_exists():
    """test_demo_run_exists checks demo run exists."""
    run = Path("/home/denver/Projects/hackthon/docs/demo_run.md")
    assert run.exists()


def test_demo_run_has_commands():
    """test_demo_run_has_commands checks demo run has commands."""
    run = Path("/home/denver/Projects/hackthon/docs/demo_run.md").read_text()
    assert "python3" in run
    assert "bid_leveler" in run
    assert "watchdog" in run


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
