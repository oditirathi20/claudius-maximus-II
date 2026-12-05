"""README tests: public setup, run, models, cost/speed, provenance.

Tests that README.md contains required information.
"""
from __future__ import annotations

import pytest

from pathlib import Path


def test_readme_exists():
    """test_readme_exists checks README.md exists."""
    readme = Path("/home/denver/Projects/hackthon/README.md")
    assert readme.exists()


def test_readme_has_setup():
    """test_readme_has_setup checks README.md has setup section."""
    readme = Path("/home/denver/Projects/hackthon/README.md").read_text()
    assert "Setup" in readme


def test_readme_has_run():
    """test_readme_has_run checks README.md has run section."""
    readme = Path("/home/denver/Projects/hackthon/README.md").read_text()
    assert "Run" in readme


def test_readme_has_models():
    """test_readme_has_models checks README.md has models section."""
    readme = Path("/home/denver/Projects/hackthon/README.md").read_text()
    assert "Models" in readme


def test_readme_has_costs():
    """test_readme_has_costs checks README.md has cost/speed section."""
    readme = Path("/home/denver/Projects/hackthon/README.md").read_text()
    assert "Cost" in readme


def test_readme_has_provenance():
    """test_readme_has_provenance checks README.md has provenance section."""
    readme = Path("/home/denver/Projects/hackthon/README.md").read_text()
    assert "Provenance" in readme


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
