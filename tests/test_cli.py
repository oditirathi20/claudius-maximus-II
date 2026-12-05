"""CLI tests: run, approve, reject, resume, status, log."""
from __future__ import annotations

import pytest
import os
import tempfile
from common.schemas import Job, Step, Approval
from conductor.main import ConductorCLI
from common.store import Store


class MockExecutor:
    """Mock executor for testing."""
    def __init__(self):
        self.job_id = None
    
    def run_job(self):
        """Mock run_job for testing."""
        pass


def test_init():
    """CLI initializes with db_path."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "test.db")
        cli = ConductorCLI(db_path)
        assert cli.db is not None


def test_parse_goal_full():
    """parse_goal extracts all fields from a complete goal."""
    cli = ConductorCLI("/tmp/fake.db")
    result = cli._parse_goal("Award the 480V switchgear for project alpha by 2027-03-15 within budget 1200000")
    
    assert result is not None
    assert result["package"] == "480V switchgear"
    assert result["project"] == "alpha"
    assert result["need_by"] == "2027-03-15"
    assert result["budget"]["amount"] == 1200000


def test_parse_goal_missing_package():
    """parse_goal returns None if package is missing."""
    cli = ConductorCLI("/tmp/fake.db")
    result = cli._parse_goal("Award something for project alpha by 2027-03-15 within budget 1200000")
    
    assert result is None


def test_parse_goal_missing_project():
    """parse_goal returns None if project is missing."""
    cli = ConductorCLI("/tmp/fake.db")
    result = cli._parse_goal("Award the 480V switchgear for alpha by 2027-03-15 within budget 1200000")
    
    assert result is None


def test_parse_goal_missing_need_by():
    """parse_goal returns None if need-by is missing."""
    cli = ConductorCLI("/tmp/fake.db")
    goal_text = "Award the 480V switchgear for project alpha by 2027-03-15 within budget 1200000"
    # Remove the date
    goal_text = goal_text.replace("by 2027-03-15", "")
    result = cli._parse_goal(goal_text)
    
    assert result is None


def test_run_goal():
    """run_goal processes a goal and creates a job."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "test.db")
        store = Store(db_path)
        cli = ConductorCLI(db_path)
        
        # Mock the executor
        cli.executor = MockExecutor()
        
        # Run goal
        goal_text = "Award the 480V switchgear for project alpha by 2027-03-15 within budget 1200000"
        cli.run_goal(goal_text)
        
        # Verify job was created
        jobs = store.get_jobs()
        assert len(jobs) == 1
        assert jobs[0]["job_id"].startswith("job-")


def test_run_goal_missing_fields():
    """run_goal handles missing fields gracefully."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "test.db")
        store = Store(db_path)
        cli = ConductorCLI(db_path)
        
        # Mock the executor
        cli.executor = MockExecutor()
        
        # Run goal with missing fields
        goal_text = "Award something for alpha by 2027-03-15 within budget 1200000"
        cli.run_goal(goal_text)
        
        # Should not raise
        assert True


def test_resume():
    """resume loads state from database."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "test.db")
        store = Store(db_path)
        cli = ConductorCLI(db_path)
        
        # Resume should not raise
        cli.resume()
        assert True


def test_status():
    """status shows job information."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "test.db")
        store = Store(db_path)
        cli = ConductorCLI(db_path)
        
        # Status should not raise
        cli.status()
        assert True


def test_log():
    """log shows action log."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = os.path.join(tmpdir, "test.db")
        store = Store(db_path)
        cli = ConductorCLI(db_path)
        
        # Log should not raise
        cli.log()
        assert True
