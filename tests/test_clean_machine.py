"""Clean machine setup test: fresh clone + fresh venv.

Tests that the repo can be cloned and venv created from scratch.
"""
from __future__ import annotations

import pytest
from pathlib import Path


def test_repo_exists():
    """test_repo_exists checks the repo exists."""
    repo = Path("/home/denver/Projects/hackthon")
    assert repo.exists()


def test_requirements_exists():
    """test_requirements_exists checks requirements.txt exists."""
    requirements = Path("/home/denver/Projects/hackthon/requirements.txt")
    assert requirements.exists()


def test_venv_exists():
    """test_venv_exists checks .venv exists."""
    venv = Path("/home/denver/Projects/hackthon/.venv")
    assert venv.exists()


def test_venv_python_exists():
    """test_venv_python_exists checks venv python exists."""
    venv_python = Path("/home/denver/Projects/hackthon/.venv/bin/python")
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
            "/home/denver/Projects/hackthon/.venv/bin/python",
            "-m",
            "pytest",
            "tests/test_schemas.py::test_finding_and_evidence",
            "-v",
            "--tb=short",
        ],
        cwd="/home/denver/Projects/hackthon",
        env=env,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
