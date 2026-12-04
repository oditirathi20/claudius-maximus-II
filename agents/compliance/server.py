"""Compliance Checker MCP server (docs/compliance_checker.md §3).

Run: python -m agents.compliance.server   (stdio transport)
Document paths are relative to the project folder (KAYA_PROJECT_DIR).
Errors come back as {"error": {"type", "message"}}.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable

if __package__ in (None, ""):  # started as a script path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from agents.compliance import checker, requirements
from agents.compliance.deps import Deps

load_dotenv()
mcp = FastMCP("compliance")


def _deps(job_id: str) -> Deps:
    return Deps(os.getenv("KAYA_PROJECT_DIR", "data/project_alpha"), job_id)


def _safe(fn: Callable[[], dict]) -> dict:
    try:
        return fn()
    except Exception as exc:  # the caller gets a structured error, not a trace
        return {"error": {"type": type(exc).__name__, "message": str(exc)}}


@mcp.tool()
def extract_requirements(spec_doc_id: str, section: str | None = None, job_id: str = "adhoc") -> dict:
    """Extract atomic, checkable requirements from a specification document, each with a verified quote and page. Example: spec_doc_id="spec/26_13_00_switchgear.pdf"."""

    def run() -> dict:
        deps = _deps(job_id)
        found, rejected, missed = requirements.extract(deps, deps.ingest(spec_doc_id), section)
        return {"requirements": found, "rejected_requirements": rejected, "uncovered_clauses": missed}

    return _safe(run)


@mcp.tool()
def check_submittal(spec_doc_id: str, submittal_doc_id: str, section: str | None = None, job_id: str = "adhoc") -> dict:
    """Check a supplier submittal or datasheet against a specification, requirement by requirement (complies, deviates, missing, unclear), citing both documents; also reports missing certifications and internal contradictions. Example: spec_doc_id="spec/26_13_00_switchgear.pdf", submittal_doc_id="submittals/subA.pdf"."""
    return _safe(lambda: checker.check_submittal(_deps(job_id), spec_doc_id, submittal_doc_id, section).model_dump())


@mcp.tool()
def get_blocking_deviations(report_id: str) -> dict:
    """List only the deviations and missing items that block approval, from an earlier check_submittal report. Example: report_id="cr-0123456789ab"."""
    return _safe(lambda: {"blocking": checker.blocking_deviations(report_id)})


@mcp.tool()
def check_single(report_id: str, req_id: str, submittal_doc_id: str, job_id: str = "adhoc") -> dict:
    """Re-check one requirement of a report against a submittal with a fresh model call. Example: report_id="cr-0123456789ab", req_id="q-003", submittal_doc_id="submittals/subA.pdf"."""
    return _safe(lambda: checker.check_single(_deps(job_id), report_id, req_id, submittal_doc_id))


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
