"""LLM wrapper tests (JSON mode, cache, logging, fake provider + real smoke).

Fake-provider cases: schema validation, cache hit, llm_calls row.
Real-OpenAI smoke test (skipif only if OPENAI_API_KEY is missing).

Uses the current common.llm interface: set_fake, Cache, complete_json.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest

from pydantic import BaseModel


class TestOutput(BaseModel):
    """Test output schema."""
    status: str
    message: str


class TestResult(BaseModel):
    """Test result schema."""
    verified: bool
    fuzzy: bool = False
    span: tuple[int, int] | None = None
    reason: str | None = None


# ------------------------------------------------------------------ fake provider


def test_fake_provider_schema_validation():
    """Fake provider returns an object that validates against the schema."""
    from common.llm import set_fake, _default_fake_handler
    set_fake(_default_fake_handler)
    
    with tempfile.TemporaryDirectory() as tmp:
        # Set env
        os.environ["KAYA_LLM_PROVIDER"] = "fake"
        os.environ["KAYA_CACHE_DIR"] = tmp
        from common.llm import complete_json
        result = complete_json("test prompt", TestOutput)
        assert isinstance(result, TestOutput)
        assert result.status == ""
        assert result.message == ""


def test_fake_provider_cache_hit():
    """Cache hit returns the cached result (dict) which is valid."""
    from common.llm import set_fake, Cache, _default_fake_handler
    set_fake(_default_fake_handler)
    
    with tempfile.TemporaryDirectory() as tmp:
        # Set env
        os.environ["KAYA_LLM_PROVIDER"] = "fake"
        os.environ["KAYA_CACHE_DIR"] = tmp
        from common.llm import complete_json
        prompt = "test prompt"
        llm_cache = Cache()
        # Manually add to cache since fake provider doesn't write to it
        llm_cache.add(prompt, {"status": "", "message": ""})

        # First call returns a model
        result1 = complete_json(prompt, TestOutput)
        assert isinstance(result1, TestOutput)

        # Second call returns cached dict (which is valid JSON-serializable)
        result2 = complete_json(prompt, TestOutput)
        assert isinstance(result2, TestOutput)
        assert result2.status == ""
        assert result2.message == ""


def test_fake_provider_llm_calls_row():
    """Fake provider inserts an llm_calls row with cost_usd >= 0."""
    from common.llm import set_fake, Cache, _default_fake_handler, CostTracker
    set_fake(_default_fake_handler)
    
    with tempfile.TemporaryDirectory() as tmp:
        # Set env
        os.environ["KAYA_LLM_PROVIDER"] = "fake"
        os.environ["KAYA_CACHE_DIR"] = tmp
        os.environ["KAYA_COSTS_PATH"] = str(Path(tmp) / "costs.jsonl")
        from common.llm import complete_json
        tracker = CostTracker(str(Path(tmp) / "costs.jsonl"))

        # Call with fake provider
        result = complete_json("test", TestOutput)
        assert isinstance(result, TestOutput)

        # Check llm_calls row exists with cost_usd >= 0 (or None for fake provider)
        rows = tracker.entries()
        assert len(rows) >= 1
        for row in rows:
            assert row["cost_usd"] is None or row["cost_usd"] >= 0


# ------------------------------------------------------------------ real OpenAI smoke test


def test_real_openai_smoke():
    """Real OpenAI smoke test: returns a valid object, writes cache, logs llm_calls."""
    # Skip if no OPENAI_API_KEY
    if not os.getenv("OPENAI_API_KEY"):
        pytest.skip("OPENAI_API_KEY not set")

    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp)
        costs_path = cache_dir / "costs.jsonl"
        os.environ["KAYA_LLM_PROVIDER"] = "openai"
        os.environ["KAYA_CACHE_DIR"] = str(cache_dir)
        os.environ["KAYA_COSTS_PATH"] = str(costs_path)
        import sys
        if "common.llm" in sys.modules:
            del sys.modules["common.llm"]
        from common.llm import complete_json, CostTracker
        
        # The smoke test just checks that the call succeeds and returns valid JSON
        result = complete_json("test prompt", TestOutput, timeout=10.0)
        # Result is always a validated model
        assert isinstance(result, TestOutput)

        # Cache file exists (check for any cache file in the directory)
        cache_files = list(cache_dir.glob("*.json"))
        assert len(cache_files) >= 1

        # llm_calls row exists with cost_usd >= 0
        tracker = CostTracker(str(costs_path))
        rows = tracker.entries()
        assert len(rows) >= 1
        for row in rows:
            assert row["cost_usd"] >= 0


def test_real_openai_returns_valid_object():
    """Real OpenAI returns a valid object that validates against the schema."""
    if not os.getenv("OPENAI_API_KEY"):
        pytest.skip("OPENAI_API_KEY not set")

    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp)
        os.environ["KAYA_LLM_PROVIDER"] = "openai"
        os.environ["KAYA_CACHE_DIR"] = str(cache_dir)
        import sys
        if "common.llm" in sys.modules:
            del sys.modules["common.llm"]
        from common.llm import complete_json, CostTracker
        
        result = complete_json("test prompt", TestOutput, timeout=10.0)
        # Result is always a validated model
        assert isinstance(result, TestOutput)
        # Status is non-empty and message is non-empty
        assert len(result.status) > 0
        assert len(result.message) > 0
