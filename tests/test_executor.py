"""Executor tests: happy path (conductor/executor.py)."""
from __future__ import annotations

import pytest
from common.schemas import Job, Step, Finding
from conductor.executor import Executor
from conductor.mcp_client import McpClient, StructuredError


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

    def save_step(self, step_id: str, status: str) -> None:
        # Merge with existing step data
        if step_id in self._steps:
            # Preserve all existing fields and update status
            existing = self._steps[step_id]
            # Update status and preserve all other fields
            updated = {**existing, "status": status}
            self._steps[step_id] = updated
        else:
            # Create new step with required fields
            self._steps[step_id] = {
                "step_id": step_id,
                "job_id": step_id,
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


def test_init():
    """Executor initializes with db_path and mcp_servers."""
    executor = Executor("/tmp/test.db", {"test": "mcp test"})
    assert executor.job_id is None


def test_route_to_tool_by_agent():
    """Routing matches tool by agent name."""
    mock_client = McpClient({"ingester": "mcp ingest"})
    mock_client.list_tools = lambda: [
        {"server": "ingester", "tool_name": "ingest_documents", "description": "Ingest documents", "inputSchema": {}},
    ]

    class MockExecutor(Executor):
        def __init__(self):
            self.job_id = "job-001"
            self.mcp_client = mock_client

    executor = MockExecutor()
    
    step = Step(
        step_id="step-1-ingest",
        job_id="job-001",
        name="Ingest documents",
        depends_on=[],
        agent="ingester",
        tool="ingest_documents",
    )
    
    server, tool = executor._route_to_tool(step)
    assert server == "ingester"
    assert tool == "ingest_documents"


def test_route_to_tool_by_description():
    """Routing matches tool by description keywords."""
    mock_client = McpClient({"test": "mcp test"})
    mock_client.list_tools = lambda: [
        {"server": "test", "tool_name": "process_data", "description": "Process documents and extract data", "inputSchema": {}},
    ]

    class MockExecutor(Executor):
        def __init__(self):
            self.job_id = "job-001"
            self.mcp_client = mock_client

    executor = MockExecutor()
    
    step = Step(
        step_id="step-process",
        job_id="job-001",
        name="Process documents",
        depends_on=[],
        agent="test",
        tool=None,
    )
    
    server, tool = executor._route_to_tool(step)
    assert server == "test"
    assert tool == "process_data"


def test_route_to_tool_fallback():
    """Routing falls back to agent/tool if no match."""
    mock_client = McpClient({})
    mock_client.list_tools = lambda: []

    class MockExecutor(Executor):
        def __init__(self):
            self.job_id = "job-001"
            self.mcp_client = mock_client

    executor = MockExecutor()
    
    step = Step(
        step_id="step-1",
        job_id="job-001",
        name="Some step",
        depends_on=[],
        agent="fallback",
        tool="fallback_tool",
    )
    
    server, tool = executor._route_to_tool(step)
    assert server == "fallback"
    assert tool == "fallback_tool"


def test_next_ready_step():
    """next_ready_step returns step with dependencies satisfied."""
    mock_db = MockStore()
    
    class MockExecutor(Executor):
        def __init__(self):
            self.job_id = "job-001"
            self.db = mock_db

    executor = MockExecutor()
    
    # Set up job first
    executor.db.save_job("job-001", "planning")
    
    executor.db.set_step("step-1", {"step_id": "step-1", "job_id": "job-001", "name": "Step 1", "depends_on": [], "status": "pending"})
    executor.db.set_step("step-2", {"step_id": "step-2", "job_id": "job-001", "name": "Step 2", "depends_on": ["step-1"], "status": "pending"})
    
    step = executor._next_ready_step()
    assert step.step_id == "step-1"
    
    executor.db.save_step("step-1", "done")
    
    step = executor._next_ready_step()
    assert step.step_id == "step-2"


def test_run_job_empty():
    """run_job does nothing if no steps."""
    mock_db = MockStore()
    
    class MockExecutor(Executor):
        def __init__(self):
            self.job_id = "job-001"
            self.db = mock_db

    executor = MockExecutor()
    executor.run_job()  # Should not raise


def test_run_step_happy_path():
    """run_step runs successfully through happy path."""
    mock_db = MockStore()
    
    class MockMcpClient(McpClient):
        def __init__(self, servers: dict[str, str]):
            super().__init__(servers)
            self.call_count = 0
        
        def call(self, server: str, tool: str, args: dict, timeout: float = 30.0, max_retries: int = 3, backoff: float = 1.0) -> dict:
            self.call_count += 1
            return {"result": {"status": "success"}, "error": None, "retry_count": 0}

    class MockExecutor(Executor):
        def __init__(self):
            self.job_id = "job-001"
            self.db = mock_db
            self.mcp_client = MockMcpClient({"test": "mcp test"})

    executor = MockExecutor()
    
    # Set up job
    executor.db.save_job("job-001", "running")
    
    # Create step (stored first, as the planner does)
    step = Step(
        step_id="step-1",
        job_id="job-001",
        name="Step 1",
        depends_on=[],
        agent="test",
        tool="test_tool",
        idempotency_key="key-1",
        output_ref="out-1",
    )
    executor.db.set_step("step-1", step.model_dump())

    # Run step
    result = executor.run_step(step)

    # Verify step was marked done
    assert executor.db.get_step("step-1").status == "done"

    # Verify result was persisted under the step's output_ref
    assert "out-1" in executor.db._outputs
    
    # Verify ledger was recorded
    assert executor.db.has_ledger_entry("key-1")
    
    # Verify MCP client was called
    assert executor.mcp_client.call_count == 1


def test_run_step_with_approval():
    """run_step marks step as waiting_human if approval required."""
    mock_db = MockStore()
    
    class MockMcpClient(McpClient):
        def __init__(self, servers: dict[str, str]):
            super().__init__(servers)
            self.call_count = 0
        
        def call(self, server: str, tool: str, args: dict, timeout: float = 30.0, max_retries: int = 3, backoff: float = 1.0) -> dict:
            self.call_count += 1
            return {"result": {"status": "success"}, "error": None, "retry_count": 0}

    class MockExecutor(Executor):
        def __init__(self):
            self.job_id = "job-001"
            self.db = mock_db
            self.mcp_client = MockMcpClient({"test": "mcp test"})

    executor = MockExecutor()
    
    # Set up job
    executor.db.save_job("job-001", "running")
    
    # Create step with approval required (stored first, as the planner does)
    step = Step(
        step_id="step-1",
        job_id="job-001",
        name="Step 1",
        depends_on=[],
        agent="test",
        tool="test_tool",
        requires_approval=True,
    )
    executor.db.set_step("step-1", step.model_dump())

    # Run step
    executor.run_job()
    
    # Verify step was marked waiting_human
    assert executor.db.get_step("step-1").status == "waiting_human"


def test_resume_happy_path():
    """resume recovers from interrupted run."""
    mock_db = MockStore()
    
    class MockMcpClient(McpClient):
        def __init__(self, servers: dict[str, str]):
            super().__init__(servers)
            self.call_count = 0
        
        def call(self, server: str, tool: str, args: dict, timeout: float = 30.0, max_retries: int = 3, backoff: float = 1.0) -> dict:
            self.call_count += 1
            return {"result": {"status": "success"}, "error": None, "retry_count": 0}

    class MockExecutor(Executor):
        def __init__(self):
            self.job_id = "job-001"
            self.db = mock_db
            self.mcp_client = MockMcpClient({"test": "mcp test"})

    executor = MockExecutor()
    
    # Set up job
    executor.db.save_job("job-001", "running")
    
    # Create step with output_ref and idempotency_key
    step = Step(
        step_id="step-1",
        job_id="job-001",
        name="Step 1",
        depends_on=[],
        agent="test",
        tool="test_tool",
        idempotency_key="key-1",
        output_ref="out-1",
    )
    
    # Mark step as running (simulating interrupted run), keeping its
    # job_id/output_ref/idempotency_key from the Step above
    executor.db.set_step("step-1", {**step.model_dump(), "status": "running"})

    # Record ledger entry (simulating completed side effect)
    executor.db.record_ledger("key-1", "step", "step-1")

    # Resume
    executor.resume()

    # Verify step was marked done
    assert executor.db.get_step("step-1").status == "done"
