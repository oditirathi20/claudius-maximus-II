"""The compliance pipeline: extract, match, decide, cross-check, report."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

from common.schemas import Envelope, Evidence, Finding
from common.verify import normalize

from . import certs as cert_check
from . import contradictions, matcher, report, requirements
from .deps import Deps

AGENT, VERSION = "compliance", "0.1"


def _reports_dir() -> Path:
    return Path(os.getenv("KAYA_REPORTS_DIR", ".state/compliance"))


def load_report(report_id: str) -> dict:
    if not re.fullmatch(r"cr-[0-9a-f]{12}", report_id):
        raise ValueError(f"bad report_id: {report_id!r}")
    path = _reports_dir() / f"{report_id}.json"
    if not path.exists():
        raise KeyError(f"no such report: {report_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _save(report_id: str, data: dict) -> None:
    path = _reports_dir() / f"{report_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _apply_contradictions(results: list[dict], found: list[Finding]) -> None:
    """A verdict resting on a self-contradicted line goes to a human."""
    disputed = [(f, normalize(e.quote), e.page) for f in found for e in f.evidence]
    for r in results:
        ev = r["submittal_evidence"]
        if not ev:
            continue
        quote = normalize(ev["quote"])
        for finding, other, page in disputed:
            if page == ev["page"] and (quote in other or other in quote):
                r.update(
                    verdict="unclear", needs_human=True, blocking=False,
                    explanation=f"submittal contradicts itself: {finding.summary}. Was: {r['verdict']}",
                )
                break


def _findings(reqs: list[dict], results: list[dict]) -> list[Finding]:
    by_id = {q["req_id"]: q for q in reqs}
    actions = {
        "deviates": "Reject or request a revised submittal",
        "missing": "Request the missing information from the supplier",
        "unclear": "Engineer to review",
    }
    out = []
    for r in results:
        if r["verdict"] == "complies":
            continue
        q = by_id[r["req_id"]]
        evidence = [Evidence(**q["spec_evidence"])]
        if r["submittal_evidence"]:
            evidence.append(Evidence(**r["submittal_evidence"]))
        evidence += [Evidence(**e) for e in r["extra_evidence"]]
        out.append(
            Finding(
                finding_id=f"cc-{len(out) + 1:04d}",
                type="info" if r["verdict"] == "unclear" else "deviation",
                summary=f"[{r['verdict']}{', blocking' if r['blocking'] else ''}] {q['text']}: {r['explanation']}",
                status="needs_human" if r["needs_human"] else "verified",
                confidence=r["confidence"],
                evidence=evidence,
                recommended_action=actions[r["verdict"]],
            )
        )
    return out


def check_submittal(deps: Deps, spec_path: str, submittal_path: str, section: str | None = None) -> Envelope:
    started = time.monotonic()
    first_call = len(deps.calls)
    spec_id, sub_id = deps.ingest(spec_path), deps.ingest(submittal_path)
    if spec_id == sub_id:
        raise ValueError("spec and submittal must be different documents")
    reqs, rejected, missed = requirements.extract(deps, spec_id, section)
    if not reqs:
        raise ValueError(f"no verifiable requirements found in {spec_id}")
    matches = matcher.find_matches(deps, reqs, sub_id)
    results = [matcher.decide(deps, q, matches.get(q["req_id"]), sub_id) for q in reqs]
    conflicts = contradictions.scan(deps, sub_id)
    _apply_contradictions(results, conflicts)
    results = report.sort_results(results)
    certificates = cert_check.check(reqs, results)
    findings = _findings(reqs, results) + conflicts
    findings += [
        Finding(
            finding_id=f"cc-u{n:03d}", type="info", status="needs_human", confidence=0.0,
            summary=f"Spec clause not checked, review by hand: {c['quote']}",
            evidence=[Evidence(**c)], recommended_action="Engineer to review",
        )
        for n, c in enumerate(missed, 1)
    ]

    digest = hashlib.sha256("|".join([deps.job_id, spec_id, sub_id, section or ""]).encode()).hexdigest()
    report_id = f"cr-{digest[:12]}"
    result = {
        "report_id": report_id,
        "spec_doc_id": spec_id,
        "submittal_doc_id": sub_id,
        "requirements": reqs,
        "results": results,
        "summary": report.summarize(results, certificates, conflicts),
        "certs": certificates,
        "contradictions": [f.model_dump() for f in conflicts],
        "rejected_requirements": rejected,
        "uncovered_clauses": missed,
        "pages_searched": deps.store.page_count(sub_id),
    }
    _save(report_id, result)
    return Envelope(
        agent=AGENT, version=VERSION, job_id=deps.job_id, findings=findings, result=result,
        needs_human=bool(rejected or missed or conflicts or any(r["needs_human"] for r in results)),
        run_meta=deps.tracker.run_meta(deps.calls[first_call:], time.monotonic() - started),
    )


def blocking_deviations(report_id: str) -> list[dict]:
    data = load_report(report_id)
    by_id = {q["req_id"]: q for q in data["requirements"]}
    return [{**r, "requirement": by_id[r["req_id"]]} for r in data["results"] if r["blocking"]]


def check_single(deps: Deps, report_id: str, req_id: str, submittal_path: str) -> dict:
    """Ask the model again (no cache) about one requirement."""
    data = load_report(report_id)
    req = next((q for q in data["requirements"] if q["req_id"] == req_id), None)
    if req is None:
        raise KeyError(f"{req_id} is not in report {report_id}")
    sub_id = deps.ingest(submittal_path)
    matches = matcher.find_matches(deps, [req], sub_id, use_cache=False)
    result = matcher.decide(deps, req, matches.get(req_id), sub_id)
    _apply_contradictions([result], [Finding(**f) for f in data["contradictions"] if f["evidence"][0]["doc_id"] == sub_id])
    return result
