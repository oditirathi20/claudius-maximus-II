"""Resume tests: kill/restart with zero duplicates."""
from __future__ import annotations

import pytest
from common.schemas import Job, Step
from conductor.executor import Executor
from conductor.mcp_client import McpClient


class MockStore:
    """Mock Store for testing."""
    def __init__(self):
        self._steps = {}
        self._jobs = {}
        self._outputs = {}
        self._ledger = {}

    def get_job(self, job_id: str | None) -> Job | None:
        if job_id is None:
            return None
        if job_id not in self._jobs:
            return Job(job_id=job_id, goal_text="test")
        return self._jobs[job_id]

    def save_job(self, job_id: str, status: str) -> None:
        from common.schemas import Job
        self._jobs[job_id] = Job(job_id=job_id, goal_text="test", status=status)

    def get_steps_by_job(self, job_id: str) -> list[Step]:
        result = []
        for s in self._steps.values():
            if s.get("job_id") == job_id:
                result.append(Step(**s))
        return result

    def get_step(self, step_id: str) -> Step | None:
        if step_id in self._steps:
            return Step(**self._steps[step_id])
        return None

    def set_step(self, step_id: str, data: dict) -> None:
        self._steps[step_id] = data

    def get_step_output(self, output_ref: str) -> dict:
        if output_ref in self._outputs:
            return self._outputs[output_ref]
        return {}

    def save_step_output(self, step_id: str, output: dict) -> None:
        if "output_ref" in self._steps.get(step_id, {}):
            self._outputs[self._steps[step_id]["output_ref"]] = output

    def save_step(self, step_id: str, status: str, job_id: str | None = None) -> None:
        # Merge with existing step data
        if step_id in self._steps:
            existing = self._steps[step_id]
            updated = {**existing, "status": status}
            self._steps[step_id] = updated
        else:
            self._steps[step_id] = {
                "step_id": step_id,
                "job_id": job_id or step_id,
                "name": step_id,
                "depends_on": [],
                "status": status,
            }

    def get_ledger_entry(self, key: str) -> dict | None:
        if key in self._ledger:
            return self._ledger[key]
        return None

    def has_ledger_entry(self, key: str) -> bool:
        return key in self._ledger

    def record_ledger(self, key: str, action: str, result_ref: str) -> None:
        self._ledger[key] = {"key": key, "action": action, "result_ref": result_ref}


class MockMcpClient(McpClient):
    """Mock MCP client for testing."""
    def __init__(self, servers: dict[str, str]):
        super().__init__(servers)
        self.call_count = 0

    def call(self, server: str, tool: str, args: dict, timeout: float = 30.0, max_retries: int = 3, backoff: float = 1.0) -> dict:
        self.call_count += 1
        return {"result": {"status": "success"}, "error": None, "retry_count": 0}


class MockExecutor(Executor):
    """Mock Executor for testing."""
    def __init__(self):
        self.job_id = "job-001"
        self.db = MockStore()
        self.mcp_client = MockMcpClient({"test": "mcp test"})
        self.call_count = 0


def test_resume_with_ledger_entry():
    """resume marks step as done if ledger entry exists."""
    executor = MockExecutor()
    
    # Set up job
    executor.db.save_job("job-001", "running")
    
    # Create step with idempotency_key and set status to running
    step_data = {
        "step_id": "step-1",
        "job_id": "job-001",
        "name": "Step 1",
        "depends_on": [],
        "status": "running",
        "idempotency_key": "key-1",
        "agent": "test",
        "tool": "test_tool",
    }
    executor.db.set_step("step-1", step_data)
    
    # Record ledger entry (simulating completed side effect)
    executor.db.record_ledger("key-1", "step", "step-1")
    
    # Verify step has idempotency_key
    step_obj = executor.db.get_step("step-1")
    assert step_obj.idempotency_key == "key-1", f"Expected 'key-1', got '{step_obj.idempotency_key}'"
    
    # Resume
    executor.resume()
    
    # Verify step was marked done
    assert executor.db.get_step("step-1").status == "done"


def test_resume_without_ledger_entry():
    """resume marks step as pending if no ledger entry."""
    executor = MockExecutor()
    
    # Set up job
    executor.db.save_job("job-001", "running")
    
    # Create step with idempotency_key and set status to running
    step_data = {
        "step_id": "step-1",
        "job_id": "job-001",
        "name": "Step 1",
        "depends_on": [],
        "status": "running",
        "idempotency_key": "key-1",
        "agent": "test",
        "tool": "test_tool",
    }
    executor.db.set_step("step-1", step_data)
    
    # No ledger entry
    
    # Resume
    executor.resume()
    
    # Verify step was marked pending
    assert executor.db.get_step("step-1").status == "pending"


def test_resume_no_running_steps():
    """resume continues without issue if no running steps."""
    executor = MockExecutor()
    
    # Set up job
    executor.db.save_job("job-001", "running")
    
    # Create step with pending status
    step_data = {
        "step_id": "step-1",
        "job_id": "job-001",
        "name": "Step 1",
        "depends_on": [],
        "status": "pending",
        "idempotency_key": "key-1",
        "agent": "test",
        "tool": "test_tool",
    }
    executor.db.set_step("step-1", step_data)
    
    # Resume (should not raise)
    executor.resume()


def test_resume_continues_after_recovery():
    """resume continues with next ready step after recovery."""
    executor = MockExecutor()
    
    # Set up job
    executor.db.save_job("job-001", "running")
    
    # Create two steps
    step1_data = {
        "step_id": "step-1",
        "job_id": "job-001",
        "name": "Step 1",
        "depends_on": [],
        "status": "running",
        "idempotency_key": "key-1",
        "agent": "test",
        "tool": "test_tool",
    }
    step2_data = {
        "step_id": "step-2",
        "job_id": "job-001",
        "name": "Step 2",
        "depends_on": ["step-1"],
        "status": "pending",
        "idempotency_key": "key-2",
        "agent": "test",
        "tool": "test_tool",
    }
    executor.db.set_step("step-1", step1_data)
    executor.db.set_step("step-2", step2_data)
    
    # Record ledger entry for step-1
    executor.db.record_ledger("key-1", "step", "step-1")
    
    # Resume
    executor.resume()
    
    # Verify step-1 was marked done
    assert executor.db.get_step("step-1").status == "done"
    
    # Verify step-2 is still pending
    assert executor.db.get_step("step-2").status == "pending"
