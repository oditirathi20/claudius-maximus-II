"""Metric definitions (docs/eval_and_demo.md §2):

trap recall, false positives per document, fabricated citations (target 0),
verifier rejection rate, calibration, ranking correctness, conflict handling
(S4/S7 pass/fail), duplicate actions after restart (target 0), cost per full
run, latency per full run, generalization (Beta vs Alpha).
"""
from __future__ import annotations


def compute(results: dict, keys: dict) -> dict:
    """TODO(metrics): implement each metric from scenario results + answer keys."""
    raise NotImplementedError
