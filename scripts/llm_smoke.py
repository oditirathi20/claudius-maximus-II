#!/usr/bin/env python3
"""One structured call through common.llm, for checking a model backend.

Examples:
    .venv/bin/python scripts/llm_smoke.py                 # OpenAI from .env
    .venv/bin/python scripts/llm_smoke.py --provider fake # offline check
    KAYA_LLM_PROVIDER=local .venv/bin/python scripts/llm_smoke.py

Exit codes: 0 ok, 2 backend/validation error.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

from pydantic import BaseModel

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from common.costs import CostTracker
from common.llm import (
    DEFAULT_LOCAL_BASE_URL,
    DEFAULT_LOCAL_MODEL,
    DEFAULT_MODEL,
    LLMError,
    complete_json,
    set_fake,
)


class SmokeAnswer(BaseModel):
    ok: bool
    echo: str


def _fake_handler(prompt: str, schema: type[BaseModel]) -> dict:
    return {"ok": True, "echo": prompt[:80]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["openai", "local", "fake"])
    parser.add_argument("--model")
    parser.add_argument("--prompt", default="Reply that the model backend is reachable.")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args(argv)

    if args.provider:
        os.environ["KAYA_LLM_PROVIDER"] = args.provider
    provider = os.getenv("KAYA_LLM_PROVIDER", "openai")
    if provider == "fake":
        set_fake(_fake_handler)
    if args.model:
        model = args.model
    elif provider == "local":
        model = os.getenv("KAYA_LOCAL_MODEL", DEFAULT_LOCAL_MODEL)
    elif provider == "fake":
        model = "fake"
    else:
        model = os.getenv("KAYA_MODEL", DEFAULT_MODEL)

    tracker = CostTracker()
    started = time.monotonic()
    try:
        answer = complete_json(
            args.prompt,
            SmokeAnswer,
            system="You are a backend smoke test. Reply with the JSON schema only.",
            agent="llm-smoke",
            job_id="llm-smoke",
            model=args.model,
            use_cache=False,
            timeout=args.timeout,
            tracker=tracker,
        )
    except LLMError as exc:
        print(f"llm_smoke: FAIL provider={provider} model={model}: {exc}", file=sys.stderr)
        return 2
    latency = time.monotonic() - started
    entries = tracker.entries(agent="llm-smoke")
    cost = entries[-1].get("cost_usd") if entries else None
    cost_text = "unpriced" if cost is None else f"{cost:.6f}"

    extra = ""
    if provider == "local":
        extra = f" base_url={os.getenv('KAYA_LOCAL_BASE_URL', DEFAULT_LOCAL_BASE_URL)}"
    print(
        f"llm_smoke: ok provider={provider} model={model}{extra} "
        f"latency_s={latency:.3f} cost_usd={cost_text}"
    )
    print(f"answer: {answer.model_dump()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
