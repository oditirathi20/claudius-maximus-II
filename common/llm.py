"""Single LLM wrapper for every model call.

JSON-mode/structured output with schema validation (re-ask once on invalid
JSON), retries with backoff, timeouts, disk cache keyed by prompt hash (dev
speed + reproducible evals), and logging of model/tokens/latency/cost to the
`llm_calls` table. Model name configurable by env var; pluggable for a local
model later.

No component may call a model directly. See docs/shared_infrastructure.md §5.
"""
from __future__ import annotations

from typing import Any


def complete_json(prompt: str, schema: type[Any], **kwargs: Any) -> Any:
    """Call the configured model and return an object validated against `schema`.

    TODO(llm): retries with backoff; timeouts; disk cache by prompt hash;
    record cost/latency/tokens; model name from env var.
    """
    raise NotImplementedError
