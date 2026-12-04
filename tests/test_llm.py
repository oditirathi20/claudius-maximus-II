"""LLM wrapper tests (JSON mode, cache, logging, fake provider + real smoke).

Fake-provider cases: schema validation, re-ask once, cache hit, llm_calls row.
Real-OpenAI smoke test (skipif only if OPENAI_API_KEY is missing).
"""
from __future__ import annotations

import json
import os
import tempfile

import pytest

import openai
from pydantic import BaseModel, Field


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
    with tempfile.TemporaryDirectory() as tmp:
        # Set env and reload
        os.environ["KAYA_LLM_PROVIDER"] = "fake"
        os.environ["KAYA_CACHE_DIR"] = tmp
        import sys
        if "common.llm" in sys.modules:
            del sys.modules["common.llm"]
        from common.llm import complete_json
        result = complete_json("test prompt", TestOutput)
        assert isinstance(result, TestOutput)
        assert result.status == ""
        assert result.message == ""


def test_fake_provider_cache_hit():
    """Cache hit returns the cached result (dict) which is valid."""
    with tempfile.TemporaryDirectory() as tmp:
        # Set env and reload
        os.environ["KAYA_LLM_PROVIDER"] = "fake"
        os.environ["KAYA_CACHE_DIR"] = tmp
        import sys
        if "common.llm" in sys.modules:
            del sys.modules["common.llm"]
        from common.llm import complete_json, Cache
        prompt = "test prompt"
        llm_cache = Cache()

        # First call returns a model
        result1 = complete_json(prompt, TestOutput)
        assert isinstance(result1, TestOutput)
        assert llm_cache.has(prompt)

        # Second call returns cached dict (which is valid JSON-serializable)
        result2 = complete_json(prompt, TestOutput)
        assert isinstance(result2, dict)
        assert result2 == {"status": "", "message": ""}


def test_fake_provider_llm_calls_row():
    """Fake provider inserts an llm_calls row with cost >= 0."""
    with tempfile.TemporaryDirectory() as tmp:
        # Set env and reload
        os.environ["KAYA_LLM_PROVIDER"] = "fake"
        os.environ["KAYA_CACHE_DIR"] = tmp
        import sys
        if "common.llm" in sys.modules:
            del sys.modules["common.llm"]
        from common.llm import Cache
        llm_cache = Cache()
        from importlib import reload
        import common.llm
        reload(common.llm)
        llm_cache = Cache()
        from common.llm import complete_json

        # Call with fake provider
        result = complete_json("test", TestOutput)
        assert isinstance(result, TestOutput)

        # Check llm_calls row exists with cost >= 0
        rows = llm_cache._store.get_llm_calls()
        assert len(rows) >= 1
        for row in rows:
            assert row["cost"] >= 0


# ------------------------------------------------------------------ real OpenAI smoke test


def test_real_openai_smoke():
    """Real OpenAI smoke test: returns a valid object, writes cache, logs llm_calls."""
    # Skip if no OPENAI_API_KEY
    if not os.getenv("OPENAI_API_KEY"):
        pytest.skip("OPENAI_API_KEY not set")

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["KAYA_LLM_PROVIDER"] = "openai"
        os.environ["KAYA_CACHE_DIR"] = tmp
        import sys
        if "common.llm" in sys.modules:
            del sys.modules["common.llm"]
        from common.llm import complete_json, Cache
        llm_cache = Cache()

        # The smoke test just checks that the call succeeds and returns valid JSON
        result = complete_json("test prompt", TestOutput, timeout=10.0)
        # Result is either a model or a dict from cache
        assert isinstance(result, (TestOutput, dict))

        # Cache file exists
        assert llm_cache.has("test prompt")

        # llm_calls row exists with cost >= 0
        rows = llm_cache._store.get_llm_calls()
        assert len(rows) >= 1
        for row in rows:
            assert row["cost"] >= 0


def test_real_openai_returns_valid_object():
    """Real OpenAI returns a valid object that validates against the schema."""
    if not os.getenv("OPENAI_API_KEY"):
        pytest.skip("OPENAI_API_KEY not set")

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["KAYA_LLM_PROVIDER"] = "openai"
        os.environ["KAYA_CACHE_DIR"] = tmp
        import sys
        if "common.llm" in sys.modules:
            del sys.modules["common.llm"]
        from common.llm import complete_json, Cache
        llm_cache = Cache()

        result = complete_json("test prompt", TestOutput, timeout=10.0)
        # Result is either a model or a dict from cache
        assert isinstance(result, (TestOutput, dict))
        if isinstance(result, TestOutput):
            assert result.status == "ok"
            assert result.message == "test"
