"""Confidence scoring and abstention helpers for Bid Leveler rows and findings.

Delegates score combination to ``common.confidence.combine`` and enforces
abstention: failed verification is capped below ``CONFIDENCE_THRESHOLD``,
below-threshold items set ``needs_human=True``, and an ``unclear`` row is never
upgraded to ``included``.
"""
from __future__ import annotations

from typing import Literal

from common import confidence as common_confidence

RowStatus = Literal["included", "excluded", "unclear", "conflicting"]


def assess_confidence(
    model_confidence: float,
    verified: bool,
    rules_agree: bool | None = None,
    *,
    threshold: float | None = None,
) -> tuple[float, str, bool]:
    """Return ``(score, gate_status, needs_human)`` via ``common.confidence``.

    Pure wrapper around ``common.confidence.combine``: unverified claims are
    capped below threshold and set ``needs_human=True``; verified claims below
    threshold also set ``needs_human=True``.
    """
    score, gate_status = common_confidence.combine(
        model_confidence,
        verified,
        rules_agree=rules_agree,
        threshold=threshold,
    )
    return score, gate_status, gate_status != "verified"


def apply_row_confidence(
    status: RowStatus,
    model_confidence: float,
    verified: bool,
    *,
    required: bool = True,
    rules_agree: bool | None = None,
    threshold: float | None = None,
) -> tuple[RowStatus, float, bool]:
    """Compute ``(final_status, score, needs_human)`` for a mapped checklist row.

    - Never upgrades ``unclear`` (or ``conflicting`` / ``excluded``) to
      ``included``.
    - Downgrades ``included``/``excluded`` without verified evidence to
      ``unclear`` with ``needs_human=True``.
    - Sets ``needs_human=True`` whenever confidence is below threshold,
      verification failed, or a required row is ``unclear``/``conflicting``.
    """
    score, gate_status, low_or_unverified = assess_confidence(
        model_confidence,
        verified,
        rules_agree=rules_agree,
        threshold=threshold,
    )
    final_status: RowStatus = status
    if final_status in ("included", "excluded") and not verified:
        final_status = "unclear"

    needs_human = low_or_unverified or (
        required and final_status in ("unclear", "conflicting")
    )
    return final_status, score, needs_human


def apply_finding_confidence(
    model_confidence: float,
    verified: bool,
    *,
    rules_agree: bool | None = None,
    threshold: float | None = None,
) -> tuple[float, str, bool]:
    """Compute ``(score, status, needs_human)`` for a spec/red-flag finding."""
    return assess_confidence(
        model_confidence,
        verified,
        rules_agree=rules_agree,
        threshold=threshold,
    )
