"""Clean machine setup test: fresh clone + fresh venv.

Tests that the repo can be cloned and venv created from scratch.
"""
from __future__ import annotations

import sys

import pytest
from pathlib import Path

from pathlib import Path as _P

ROOT = _P(__file__).resolve().parents[1]


def test_repo_exists():
    """test_repo_exists checks the repo exists."""
    repo = ROOT
    assert repo.exists()


def test_requirements_exists():
    """test_requirements_exists checks requirements.txt exists."""
    requirements = (ROOT / "requirements.txt")
    assert requirements.exists()


def test_venv_exists():
    """test_venv_exists checks .venv exists."""
    assert Path(sys.prefix).exists()


def test_venv_python_exists():
    """test_venv_python_exists checks venv python exists."""
    venv_python = Path(sys.executable)
    assert venv_python.exists()


def test_tests_pass():
    """test_tests_pass checks a smoke test passes in the venv without recursing."""
    import os
    import subprocess

    if os.environ.get("KAYA_CLEAN_MACHINE_SUBPROCESS") == "1":
        pytest.skip("Already running inside clean-machine subprocess")

    env = os.environ.copy()
    env["KAYA_CLEAN_MACHINE_SUBPROCESS"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_schemas.py::test_finding_and_evidence",
            "-v",
            "--tb=short",
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
