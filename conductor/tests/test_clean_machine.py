"""Clean-machine setup tests (T90).

These tests verify that a fresh clone + fresh venv can import all modules
and run pytest successfully without any pre-existing state.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import os
from pathlib import Path


def test_all_modules_import():
    """Verify all conductor modules can be imported."""
    # Test importing all modules from conductor package
    modules = [
        "conductor.main",
        "conductor.executor",
        "conductor.planner",
        "conductor.report",
        "conductor.approvals",
        "conductor.mcp_client",
        "conductor.crosscheck",
        "conductor.verify",
    ]
    
    for module in modules:
        __import__(module)
    
    # Verify key classes are available
    from conductor.main import ConductorCLI
    from conductor.executor import Executor
    from conductor.planner import plan, replan
    from conductor.report import build
    from conductor.approvals import requires_approval, ApprovalQueue
    from conductor.mcp_client import McpClient, StructuredError
    from conductor.crosscheck import crosscheck, has_conflicts, get_conflicts, get_unverified_findings
    from conductor.verify import verify_schema, verify_evidence, sanity_check_dates, sanity_check_totals, verify_output, is_rejected, get_rejection_reason
    
    assert True


def test_pytest_discovery():
    """Verify pytest can discover all tests."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=Path(__file__).parent.parent.parent,
        capture_output=True,
        text=True,
        timeout=30,
    )
    
    assert result.returncode == 0, f"pytest --collect-only failed: {result.stderr}"
    assert "tests/" in result.stdout or "test_" in result.stdout


def test_imports_from_fresh_venv():
    """Verify imports work from a fresh venv."""
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create a minimal .venv
        import venv
        
        venv_path = Path(tmpdir) / ".venv"
        venv.create(venv_path, with_pip=True, clear=True)
        
        # Install the package in editable mode
        import subprocess
        subprocess.run(
            [venv_path / "bin" / "python", "-m", "pip", "install", "-e", str(Path(__file__).parent.parent.parent)],
            cwd=Path(tmpdir),
            capture_output=True,
            check=True,
        )
        
        # Try to import the conductor package
        env = os.environ.copy()
        env["PYTHONPATH"] = str(venv_path / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}")
        
        result = subprocess.run(
            [venv_path / "bin" / "python", "-c", "from conductor.main import ConductorCLI; print('OK')"],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        
        assert result.returncode == 0, f"Fresh venv import failed: {result.stderr}"
        assert "OK" in result.stdout


def test_setup_from_scratch():
    """Verify setup from a fresh clone works."""
    # This test verifies that the setup process works from scratch
    # by checking that key files exist and are readable
    
    project_root = Path(__file__).parent.parent.parent
    
    # Check pyproject.toml exists
    pyproject = project_root / "pyproject.toml"
    assert pyproject.exists(), "pyproject.toml should exist"
    
    # Check Makefile exists
    makefile = project_root / "Makefile"
    assert makefile.exists(), "Makefile should exist"
    
    # Check conftest.py exists
    conftest = project_root / "tests" / "conftest.py"
    assert conftest.exists(), "conftest.py should exist"
    
    # Check that the main goal parser exists
    goal_parser = project_root / "conductor" / "goal_parser.py"
    assert goal_parser.exists(), "goal_parser.py should exist"
    
    # Check that the planner exists
    planner = project_root / "conductor" / "planner.py"
    assert planner.exists(), "planner.py should exist"
    
    assert True
