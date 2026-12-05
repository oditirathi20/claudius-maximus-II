"""Local OpenAI-compatible backend tests.

These tests never touch a real model: they start a tiny HTTP server that
speaks the OpenAI chat-completions shape and point KAYA_LOCAL_BASE_URL at it.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

import common.llm as llm_mod
from common.llm import LLMError, complete_json


class LocalOut(BaseModel):
    value: str


def _server(responses: list[str]) -> tuple[ThreadingHTTPServer, str, list[dict[str, Any]], list[dict[str, str]]]:
    requests: list[dict[str, Any]] = []
    headers: list[dict[str, str]] = []
    queue = list(responses)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 (stdlib name)
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            requests.append(body)
            headers.append({k.lower(): v for k, v in self.headers.items()})
            content = queue.pop(0) if len(queue) > 1 else queue[0]
            payload = json.dumps(
                {
                    "choices": [{"message": {"content": content}}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    return server, f"http://127.0.0.1:{port}/v1", requests, headers


@pytest.fixture
def local_env(monkeypatch: pytest.MonkeyPatch, tmp_path):
    def configure(server: ThreadingHTTPServer, url: str, model: str = "test-local") -> None:
        monkeypatch.setenv("KAYA_LLM_PROVIDER", "local")
        monkeypatch.setenv("KAYA_LOCAL_BASE_URL", url)
        monkeypatch.setenv("KAYA_LOCAL_MODEL", model)
        monkeypatch.setenv("KAYA_CACHE_DIR", str(tmp_path / "cache"))
        monkeypatch.setenv("KAYA_COSTS_PATH", str(tmp_path / "costs.jsonl"))
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    return configure


def test_local_provider_sends_model_and_auth(local_env):
    server, url, requests, headers = _server(['{"value": "ok"}'])
    try:
        local_env(server, url)
        result = complete_json(
            "hello", LocalOut, agent="test", use_cache=False, timeout=5, backoff=0
        )
    finally:
        server.shutdown()
        server.server_close()
    assert result.value == "ok"
    assert requests[0]["model"] == "test-local"
    assert requests[0]["response_format"] == {"type": "json_object"}
    assert headers[0]["authorization"] == "Bearer local"


def test_local_provider_reasks_once_on_invalid_json(local_env):
    server, url, requests, _ = _server(
        ['{"wrong": true}', '{"value": "fixed"}']
    )
    try:
        local_env(server, url)
        result = complete_json(
            "hello",
            LocalOut,
            agent="test",
            use_cache=False,
            timeout=5,
            max_retries=2,
            backoff=0,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert result.value == "fixed"
    assert len(requests) == 2
    assert requests[1]["messages"][-1]["role"] == "user"
    assert "failed validation" in requests[1]["messages"][-1]["content"].lower()


def test_local_call_records_zero_cost(local_env, tmp_path):
    server, url, _, _ = _server(['{"value": "ok"}'])
    try:
        local_env(server, url)
        complete_json("hello", LocalOut, agent="test", use_cache=False, timeout=5)
    finally:
        server.shutdown()
        server.server_close()
    lines = (tmp_path / "costs.jsonl").read_text(encoding="utf-8").splitlines()
    assert lines
    assert json.loads(lines[-1])["cost_usd"] == 0.0


def test_unknown_provider_is_rejected(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("KAYA_LLM_PROVIDER", "bogus")
    with pytest.raises(LLMError, match="unknown KAYA_LLM_PROVIDER"):
        complete_json("hello", LocalOut, use_cache=False)


def test_cache_is_isolated_by_local_base_url(local_env, monkeypatch, tmp_path):
    first, url1, requests1, _ = _server(['{"value": "one"}'])
    second, url2, requests2, _ = _server(['{"value": "two"}'])
    try:
        local_env(first, url1)
        assert complete_json("same", LocalOut, use_cache=True, timeout=5).value == "one"
        monkeypatch.setenv("KAYA_LOCAL_BASE_URL", url2)
        assert complete_json("same", LocalOut, use_cache=True, timeout=5).value == "two"
        monkeypatch.setenv("KAYA_LOCAL_BASE_URL", url1)
        assert complete_json("same", LocalOut, use_cache=True, timeout=5).value == "one"
    finally:
        first.shutdown()
        first.server_close()
        second.shutdown()
        second.server_close()
    assert len(requests1) == 1
    assert len(requests2) == 1


def test_cache_is_isolated_between_cloud_and_local(local_env, monkeypatch):
    real_call = llm_mod._call_openai
    cloud_calls = 0

    def stub(messages, model, timeout, **kwargs):
        nonlocal cloud_calls
        if kwargs.get("base_url"):
            return real_call(messages, model, timeout, **kwargs)
        cloud_calls += 1
        return '{"value": "cloud"}', 1, 1

    monkeypatch.setattr(llm_mod, "_call_openai", stub)
    server, url, _, _ = _server(['{"value": "local"}'])
    try:
        local_env(server, url)
        monkeypatch.setenv("KAYA_LLM_PROVIDER", "openai")
        assert complete_json("same", LocalOut, model="same-model", timeout=5).value == "cloud"
        monkeypatch.setenv("KAYA_LLM_PROVIDER", "local")
        assert complete_json("same", LocalOut, model="same-model", timeout=5).value == "local"
        monkeypatch.setenv("KAYA_LLM_PROVIDER", "openai")
        assert complete_json("same", LocalOut, model="same-model", timeout=5).value == "cloud"
    finally:
        server.shutdown()
        server.server_close()
    assert cloud_calls == 1


def test_local_cost_uses_explicit_rates(local_env, monkeypatch, tmp_path):
    server, url, _, _ = _server(['{"value": "ok"}'])
    try:
        local_env(server, url)
        monkeypatch.setenv("KAYA_LOCAL_PRICE_IN", "1")
        monkeypatch.setenv("KAYA_LOCAL_PRICE_OUT", "2")
        complete_json("hello", LocalOut, use_cache=False, timeout=5)
    finally:
        server.shutdown()
        server.server_close()
    line = (tmp_path / "costs.jsonl").read_text(encoding="utf-8").splitlines()[-1]
    assert json.loads(line)["cost_usd"] == pytest.approx(7e-6)


def test_llm_smoke_script_fake_provider_is_offline(tmp_path: Path):
    repo = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.update(
        {
            "KAYA_LLM_PROVIDER": "fake",
            "KAYA_CACHE_DIR": str(tmp_path / "cache"),
            "KAYA_COSTS_PATH": str(tmp_path / "costs.jsonl"),
        }
    )
    proc = subprocess.run(
        [sys.executable, "scripts/llm_smoke.py", "--provider", "fake"],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert "provider=fake" in proc.stdout
    assert "cost_usd=" in proc.stdout
