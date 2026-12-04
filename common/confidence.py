"""Confidence: combine model-reported confidence + verifier result + rule checks.

Verifier fail caps confidence low; deterministic agreement raises it,
disagreement lowers it. Below the threshold (default 0.6) status becomes
`needs_human`. Calibrate on the eval set: are the low-confidence items the
wrong ones? See docs/shared_infrastructure.md §4.

The weights below are starting values, not yet calibrated.
"""
from __future__ import annotations

import math
import os

UNVERIFIED_CAP = 0.3
AGREE_BOOST = 0.3  # share of the remaining doubt removed
DISAGREE_FACTOR = 0.5


def combine(
    model_confidence: float,
    verified: bool,
    rules_agree: bool | None = None,
    threshold: float | None = None,
) -> tuple[float, str]:
    """Return (confidence, status) with status in verified/needs_human/unverified."""
    if threshold is None:
        threshold = float(os.getenv("CONFIDENCE_THRESHOLD", "0.6"))
    value = float(model_confidence)
    value = 0.0 if math.isnan(value) else min(max(value, 0.0), 1.0)
    if rules_agree is True:
        value += (1.0 - value) * AGREE_BOOST
    elif rules_agree is False:
        value *= DISAGREE_FACTOR
    if not verified:
        return round(min(value, UNVERIFIED_CAP), 4), "unverified"
    value = round(value, 4)
    return value, "verified" if value >= threshold else "needs_human"
