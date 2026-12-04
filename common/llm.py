"""Single LLM wrapper for every model call.

JSON-mode output validated against a Pydantic schema (re-ask once on invalid
output), retries with backoff, timeouts, disk cache keyed by prompt hash, and
cost/latency recording via common.costs.

No component may call a model directly. See docs/shared_infrastructure.md §5.

Env: KAYA_LLM_PROVIDER (openai|fake), KAYA_MODEL, KAYA_CACHE_DIR,
OPENAI_API_KEY. With provider "fake", register a handler with `set_fake`.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Callable, TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

from .costs import CostTracker

load_dotenv()

T = TypeVar("T", bound=BaseModel)
DEFAULT_MODEL = "gpt-4o-mini"
RETRIES = 3
_fake: Callable[[str, type], Any] | None = None


class LLMError(RuntimeError):
    """The model call failed or never produced valid output."""


def set_fake(handler: Callable[[str, type], Any] | None) -> None:
    """Offline provider for tests: handler(prompt, schema) -> dict or JSON str."""
    global _fake
    _fake = handler


def _call_openai(messages: list[dict], model: str, timeout: float) -> tuple[str, int, int]:
    """Return (text, tokens_in, tokens_out), retrying transient API errors."""
    import openai

    if not os.getenv("OPENAI_API_KEY"):
        raise LLMError("OPENAI_API_KEY is not set (see .env.example)")
    client = openai.OpenAI(timeout=timeout, max_retries=0)
    transient = (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError)
    for attempt in range(RETRIES):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0,
                response_format={"type": "json_object"},
            )
            usage = response.usage
            return (
                response.choices[0].message.content or "",
                usage.prompt_tokens if usage else 0,
                usage.completion_tokens if usage else 0,
            )
        except transient as exc:
            if attempt == RETRIES - 1:
                raise LLMError(f"model call failed after {RETRIES} tries: {exc}") from exc
            time.sleep(2**attempt)
        except openai.OpenAIError as exc:
            raise LLMError(f"model call failed: {exc}") from exc
    raise LLMError("model call failed")


def complete_json(
    prompt: str,
    schema: type[T],
    *,
    system: str = "",
    agent: str = "unknown",
    job_id: str = "",
    model: str | None = None,
    use_cache: bool = True,
    timeout: float = 60.0,
    tracker: CostTracker | None = None,
) -> T:
    """Call the configured model and return an instance of `schema`."""
    provider = os.getenv("KAYA_LLM_PROVIDER", "openai")
    if provider not in {"openai", "fake"}:
        raise LLMError(f"unknown KAYA_LLM_PROVIDER: {provider}")
    model = model or os.getenv("KAYA_MODEL", DEFAULT_MODEL)
    if provider == "fake":
        model = "fake"
        use_cache = False
    tracker = tracker or CostTracker()

    schema_json = json.dumps(schema.model_json_schema(), sort_keys=True)
    system_text = (
        f"{system}\n\nReply with one JSON object matching this JSON Schema:\n{schema_json}"
    ).strip()
    digest = hashlib.sha256(
        "\x00".join([provider, model, system_text, prompt]).encode("utf-8")
    ).hexdigest()
    cache = Path(os.getenv("KAYA_CACHE_DIR", ".cache/llm")) / f"{digest}.json"

    if use_cache and cache.exists():
        try:
            result = schema.model_validate_json(cache.read_text(encoding="utf-8"))
        except (ValidationError, ValueError):
            pass  # damaged cache entry: call again
        else:
            tracker.record(agent, job_id, model=model, cached=True, prompt_hash=digest)
            return result

    messages = [
        {"role": "system", "content": system_text},
        {"role": "user", "content": prompt},
    ]
    for attempt in (1, 2):
        started = time.monotonic()
        if provider == "fake":
            if _fake is None:
                raise LLMError("provider is 'fake' but no handler was set with set_fake()")
            raw = _fake(prompt, schema)
            text = raw if isinstance(raw, str) else json.dumps(raw)
            tokens_in = tokens_out = 0
        else:
            text, tokens_in, tokens_out = _call_openai(messages, model, timeout)
        tracker.record(
            agent,
            job_id,
            model=model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_s=time.monotonic() - started,
            prompt_hash=digest,
        )
        try:
            result = schema.model_validate_json(text)
        except (ValidationError, ValueError) as exc:
            if attempt == 2:
                raise LLMError(f"invalid JSON from model after re-ask: {exc}") from exc
            messages += [
                {"role": "assistant", "content": text},
                {"role": "user", "content": f"That failed validation:\n{exc}\nSend corrected JSON only."},
            ]
            continue
        if use_cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(result.model_dump_json(), encoding="utf-8")
            os.replace(tmp, cache)
        return result
    raise LLMError("unreachable")
