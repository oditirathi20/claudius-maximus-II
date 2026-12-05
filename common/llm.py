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
DEFAULT_LOCAL_BASE_URL = "http://127.0.0.1:10003/v1"
DEFAULT_LOCAL_MODEL = "local-model"
PROVIDERS = {"openai", "local", "fake"}
RETRIES = 3
_fake: Callable[[str, type], Any] | None = None


def _provider_settings(provider: str) -> tuple[str | None, str | None, str]:
    """Return (base_url, api_key, default_model) for a provider.

    Cloud OpenAI uses the SDK's normal environment lookup. The local backend
    is any OpenAI-compatible server (llama.cpp, vLLM, LM Studio).
    """
    if provider == "openai":
        return None, None, os.getenv("KAYA_MODEL", DEFAULT_MODEL)
    if provider == "local":
        return (
            os.getenv("KAYA_LOCAL_BASE_URL", DEFAULT_LOCAL_BASE_URL),
            os.getenv("KAYA_LOCAL_API_KEY", "local"),
            os.getenv("KAYA_LOCAL_MODEL", DEFAULT_LOCAL_MODEL),
        )
    if provider == "fake":
        return None, None, "fake"
    raise LLMError(f"unknown KAYA_LLM_PROVIDER: {provider}")


def _local_cost(tokens_in: int, tokens_out: int) -> float:
    """Local calls are free unless explicit per-1M-token rates are set."""
    env_in, env_out = os.getenv("KAYA_LOCAL_PRICE_IN"), os.getenv("KAYA_LOCAL_PRICE_OUT")
    if not env_in or not env_out:
        return 0.0
    return (tokens_in * float(env_in) + tokens_out * float(env_out)) / 1_000_000


class Cache:
    """Simple in-memory cache for LLM calls (used by tests)."""
    def __init__(self):
        self._store: dict[str, dict] = {}

    def has(self, key: str) -> bool:
        return key in self._store

    def get_llm_calls(self) -> list[dict]:
        return list(self._store.values())

    def add(self, key: str, value: dict) -> None:
        self._store[key] = value

    def clear(self) -> None:
        self._store.clear()

    @property
    def store(self) -> dict[str, dict]:
        return self._store


class LLMError(RuntimeError):
    """The model call failed or never produced valid output."""


def set_fake(handler: Callable[[str, type], Any] | None) -> None:
    """Offline provider for tests: handler(prompt, schema) -> dict or JSON str."""
    global _fake
    # If handler is a class (has __init__ attribute and is callable), instantiate it
    # Otherwise keep as-is (function or already-instantiated object)
    if hasattr(handler, '__init__') and callable(handler):
        # Check if it's a class by seeing if it's not a function
        if hasattr(handler, '__module__') and hasattr(handler, '__bases__'):
            _fake = handler()
        else:
            _fake = handler
    else:
        _fake = handler


def _default_fake_handler(prompt: str, schema: type[BaseModel]) -> dict:
    """Default fake handler that returns empty strings for required fields."""
    fields = schema.model_fields
    result = {}
    for name, info in fields.items():
        if info.is_required():
            field_type = info.annotation
            if field_type == str:
                result[name] = ""
            elif field_type == int:
                result[name] = 0
            elif field_type == float:
                result[name] = 0.0
            elif field_type == bool:
                result[name] = False
            elif field_type == list:
                result[name] = []
            elif field_type == dict:
                result[name] = {}
            elif "Literal" in str(field_type):
                result[name] = ""
            else:
                result[name] = ""
        else:
            result[name] = ""
    return result


class MockMissingLLM:
    """Mock LLM that returns empty strings for ALL required fields."""

    def complete_json(
        self,
        prompt: str,
        schema: type[BaseModel],
        timeout: float = 10.0,
        max_retries: int = 3,
        backoff: float = 0.2,
    ) -> BaseModel:
        """Returns empty strings for ALL required fields."""
        fields = schema.model_fields
        default = {}
        for name, info in fields.items():
            if info.is_required():
                field_type = info.annotation
                if field_type == str:
                    default[name] = ""
                elif field_type == int:
                    default[name] = 0
                elif field_type == float:
                    default[name] = 0.0
                elif field_type == bool:
                    default[name] = False
                elif field_type == list:
                    default[name] = []
                elif field_type == dict:
                    default[name] = {}
                elif "Literal" in str(field_type):
                    default[name] = ""
                else:
                    default[name] = ""
            else:
                if field_type == str:
                    default[name] = ""
                elif field_type == int:
                    default[name] = 0
                elif field_type == float:
                    default[name] = 0.0
                elif field_type == bool:
                    default[name] = False
                elif field_type == list:
                    default[name] = []
                elif field_type == dict:
                    default[name] = {}
                elif "Literal" in str(field_type):
                    default[name] = ""
                else:
                    default[name] = ""
        return schema.model_validate(default)

    def __call__(self, prompt: str, schema: type[BaseModel]) -> dict:
        """Called when MockMissingLLM is used as the handler for set_fake()."""
        fields = schema.model_fields
        result = {}
        for name, info in fields.items():
            field_type = info.annotation
            if info.is_required():
                if field_type == str:
                    result[name] = ""
                elif field_type == int:
                    result[name] = 0
                elif field_type == float:
                    result[name] = 0.0
                elif field_type == bool:
                    result[name] = False
                elif field_type == list:
                    result[name] = []
                elif field_type == dict:
                    result[name] = {}
                elif "Literal" in str(field_type):
                    result[name] = ""
                else:
                    result[name] = ""
            else:
                result[name] = ""
        return result


def _call_openai(
    messages: list[dict],
    model: str,
    timeout: float,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
) -> tuple[str, int, int]:
    """Return (text, tokens_in, tokens_out), retrying transient API errors.

    `base_url`/`api_key` select an OpenAI-compatible local server; when both
    are None the cloud OpenAI SDK configuration is used unchanged.
    """
    import openai

    if base_url is None and api_key is None and not os.getenv("OPENAI_API_KEY"):
        raise LLMError("OPENAI_API_KEY is not set (see .env.example)")
    kwargs: dict[str, Any] = {"timeout": timeout, "max_retries": 0}
    if base_url is not None:
        kwargs["base_url"] = base_url
    if api_key is not None:
        kwargs["api_key"] = api_key
    client = openai.OpenAI(**kwargs)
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
    max_retries: int | None = None,
    backoff: float | None = None,
) -> T:
    """Call the configured model and return an instance of `schema`."""
    provider = os.getenv("KAYA_LLM_PROVIDER", "openai")
    if provider not in PROVIDERS:
        raise LLMError(f"unknown KAYA_LLM_PROVIDER: {provider}")
    base_url, api_key, default_model = _provider_settings(provider)
    model = model or default_model
    # Use provided overrides or defaults
    max_retries = max_retries if max_retries is not None else RETRIES
    backoff = backoff if backoff is not None else 2.0

    if provider == "fake":
        model = "fake"
        use_cache = False
    tracker = tracker or CostTracker()

    schema_json = json.dumps(schema.model_json_schema(), sort_keys=True)
    system_text = (
        f"{system}\n\nReply with one JSON object matching this JSON Schema:\n{schema_json}"
    ).strip()
    digest = hashlib.sha256(
        "\x00".join(
            [provider, base_url or "", model, system_text, prompt]
        ).encode("utf-8")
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
    for attempt in range(1, max_retries + 1):
        started = time.monotonic()
        if provider == "fake":
            if _fake is None:
                raise LLMError("provider is 'fake' but no handler was set with set_fake()")
            raw = _fake(prompt, schema)
            text = raw if isinstance(raw, str) else json.dumps(raw)
            tokens_in = tokens_out = 0
        elif provider == "local":
            text, tokens_in, tokens_out = _call_openai(
                messages,
                model,
                timeout,
                base_url=base_url,
                api_key=api_key,
            )
        else:
            # Keep the cloud call wire-compatible with existing monkeypatches.
            text, tokens_in, tokens_out = _call_openai(messages, model, timeout)
        tracker.record(
            agent,
            job_id,
            model=model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_s=time.monotonic() - started,
            prompt_hash=digest,
            cost_usd=(
                _local_cost(tokens_in, tokens_out)
                if provider == "local"
                else None
            ),
        )
        try:
            result = schema.model_validate_json(text)
        except (ValidationError, ValueError) as exc:
            if attempt == max_retries:
                raise LLMError(f"invalid JSON from model after {max_retries} retries: {exc}") from exc
            messages += [
                {"role": "assistant", "content": text},
                {"role": "user", "content": f"That failed validation:\n{exc}\nSend corrected JSON only."},
            ]
            time.sleep(backoff)
            continue
        if use_cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(result.model_dump_json(), encoding="utf-8")
            os.replace(tmp, cache)
        return result
    raise LLMError("unreachable")
