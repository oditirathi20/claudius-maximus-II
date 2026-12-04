"""Confidence: combine model-reported confidence + verifier result + rule checks.

Verifier fail caps confidence low; deterministic agreement raises it,
disagreement lowers it. Below the threshold (default 0.6) status becomes
`needs_human`. Calibrate on the eval set: are the low-confidence items the
wrong ones? See docs/shared_infrastructure.md §4.
"""
from __future__ import annotations


def combine(
    model_confidence: float,
    verified: bool,
    rules_agree: bool | None = None,
    threshold: float = 0.6,
) -> tuple[float, str]:
    """Return (confidence, status) with status in verified/needs_human/unverified.

    TODO(confidence)
    """
    raise NotImplementedError
