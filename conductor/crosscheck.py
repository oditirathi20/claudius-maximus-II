"""Cross-check specialist findings; raise `conflict` findings on disagreement.

Deterministic where possible; LLM only for explaining. Never average — a
conflict is surfaced with both sides, evidence, and a suggested option; a
human decides. Rules: cheapest bid with blocking deviation -> conflict;
compliant bid missing need-by -> conflict; two specialists cite different
values for the same item -> conflict. Findings with status != verified
cannot ground the recommendation. See docs/conductor.md §7.
"""
from __future__ import annotations

from common.schemas import Finding


def crosscheck(findings: list[Finding]) -> list[Finding]:
    """Return existing findings plus any new `conflict` findings."""
    raise NotImplementedError
