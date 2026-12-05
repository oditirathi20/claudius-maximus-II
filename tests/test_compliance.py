"""Compliance pipeline on the S2 sample PDFs with a SCRIPTED model.

These test what the code does with model answers (verification, unit
decisions, abstention). They do not measure model accuracy: for that run
`python -m eval.run_compliance` with an API key.
"""
from pathlib import Path

import pytest

from agents.compliance import checker
from agents.compliance.deps import Deps
from common import llm
from common.costs import CostTracker
from common.verify import verify
from eval.run_compliance import trap_caught

PROJECT = Path(__file__).resolve().parents[1] / "data" / "project_alpha"
SPEC = "spec/26_13_00_switchgear.pdf"


def req(text, quote, page, type="feature", operator="present", value=None, unit=None):
    return dict(text=text, quote=quote, page=page, type=type, operator=operator, value=value, unit=unit)


REQS = [
    req("Seismic qualification certificate", "seismic qualification certificate", 1, "certification"),
    req("Warranty at least 24 months", "Warranty period shall be not less than 24 months", 1, "numeric", "min", 24, "months"),
    req("Serve real load of 2500 kW", "serve a real load of not less than 2500 kW", 2, "numeric", "min", 2500, "kW"),
    req("Main bus 4000 A", "Main bus continuous current rating shall be not less than 4000 A", 2, "numeric", "min", 4000, "A"),
    req("PowerSight PM-900 meters", "Power meters shall be PowerSight PM-900 or approved equal", 2),
    req("Infrared windows", "Infrared inspection windows should be provided", 2),
    req("Invented clause", "Switchgear shall be painted gold", 2),
]


def m(req_id, quote=None, page=None, judgment="complies", **extra):
    return dict(req_id=req_id, found=quote is not None, quote=quote, page=page, judgment=judgment, confidence=0.9, **extra)


MATCHES = {
    "subA": [
        m("q-001"),
        m("q-002", "Warranty: 24 months from startup", 1, submittal_value=24, unit="months"),
        # The model wrongly says it complies; the code must overrule it.
        m("q-003", "Lineup load capacity: 2500 kVA at 0.8 power factor", 2, submittal_value=2500, unit="kVA", power_factor=0.8),
        m("q-004", "Main bus continuous current: 4000 A", 2, submittal_value=4000, unit="A"),
        m("q-005", "Metering: PowerSight PM-900 power meters.", 2),
        m("q-006", "Windows are fitted on every panel", 2),  # fabricated quote
    ],
    "subB": [
        m("q-001", "Seismic qualification certificate for the assembled lineup is included.", 3),
        m("q-002", "Warranty period: 12 months from shipment.", 3, submittal_value=12, unit="months"),
        m("q-003", "Real load capacity: 2750 kW", 2, submittal_value=2750, unit="kW"),
        m("q-004", "Main bus rating: 4000 A", 1, submittal_value=4000, unit="A"),
        m("q-005", "we propose the GridEye G5 meter as an equal", 3),
        m("q-006"),
    ],
}
STATEMENTS = {
    "subA": [],
    "subB": [
        dict(attribute="main bus rating", value=4000, unit="A", quote="Main bus rating: 4000 A", page=1),
        dict(attribute="Main Bus Rating", value=3200, unit="A", quote="Main bus rating: 3200 A", page=2),
    ],
}


def scripted(prompt, schema):
    if schema.__name__ == "RawRequirements":
        return {"requirements": REQS}
    sub = "subA" if "ALPHASWITCH" in prompt else "subB"
    if schema.__name__ == "RawMatches":
        return {"matches": MATCHES[sub]}
    return {"statements": STATEMENTS[sub]}


@pytest.fixture()
def deps(tmp_path, monkeypatch):
    monkeypatch.setenv("KAYA_LLM_PROVIDER", "fake")
    monkeypatch.setenv("KAYA_REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.setenv("CONFIDENCE_THRESHOLD", "0.6")
    llm.set_fake(scripted)
    yield Deps(str(PROJECT), "job-001", CostTracker(str(tmp_path / "calls.jsonl")))
    llm.set_fake(None)


def verdicts(envelope):
    return {r["req_id"]: r["verdict"] for r in envelope.result["results"]}


def test_suba_kva_and_missing_certificate_block(deps) -> None:
    env = checker.check_submittal(deps, SPEC, "submittals/subA.pdf")
    assert verdicts(env) == {
        "q-001": "missing", "q-002": "complies", "q-003": "deviates",
        "q-004": "complies", "q-005": "complies", "q-006": "unclear",
    }
    assert env.result["summary"]["blocking"] == 2
    assert env.result["certs"][0]["present"] is False
    assert len(env.result["rejected_requirements"]) == 1  # the invented clause
    assert env.needs_human and env.run_meta.tokens_in == 0
    blocking = checker.blocking_deviations(env.result["report_id"])
    assert {b["req_id"] for b in blocking} == {"q-001", "q-003"}


def test_subb_substitution_contradiction_and_warranty(deps) -> None:
    env = checker.check_submittal(deps, SPEC, "submittals/subB.pdf")
    v = verdicts(env)
    assert (v["q-002"], v["q-004"], v["q-005"]) == ("deviates", "unclear", "unclear")
    assert v["q-006"] == "missing"
    assert not next(r for r in env.result["results"] if r["req_id"] == "q-006")["blocking"]  # "should"
    assert env.result["summary"]["contradictions"] == 1
    assert trap_caught({"expected": "contradiction", "quote": "Main bus rating: 3200 A"}, env.result)
    again = checker.check_single(deps, env.result["report_id"], "q-002", "submittals/subB.pdf")
    assert again["verdict"] == "deviates"


def test_no_unverified_citation_reaches_output(deps) -> None:
    for sub in ("subA", "subB"):
        env = checker.check_submittal(deps, SPEC, f"submittals/{sub}.pdf")
        for finding in env.findings:
            assert finding.evidence
            assert all(verify(e, deps.store).verified for e in finding.evidence)


def test_paths_and_report_ids_are_checked(deps) -> None:
    with pytest.raises(ValueError):
        deps.ingest("../../README.md")
    with pytest.raises(ValueError):
        checker.load_report("../../x")


def test_code_reads_the_unit_and_value_from_the_quote(deps) -> None:
    from agents.compliance.unit_rules import read_offer

    quote = "Lineup load capacity: 2500 kVA at 0.8 power factor"
    assert read_offer(quote, 2500, "kW") == (2500, "kVA")  # whatever unit the model claims
    assert read_offer("Rated voltage: 600 V", None, "V") == (600, "V")
    assert read_offer("Ratings 600 V and 635 V", None, "V") is None
    assert read_offer("Frequency: 60 Hz", 50, "Hz") == (60, "Hz")  # invented value ignored


def test_skipped_spec_clauses_and_related_lines_go_to_a_human(deps) -> None:
    from agents.compliance import matcher

    env = checker.check_submittal(deps, SPEC, "submittals/subA.pdf")
    clauses = " ".join(c["quote"] for c in env.result["uncovered_clauses"])
    assert "drawout" in clauses and "silver-plated" in clauses  # the script omits both
    assert any(f.finding_id.startswith("cc-u") for f in env.findings)
    deps.ingest("submittals/subA.pdf")
    near = matcher.related_line(deps, "subA.pdf", {"text": "Enclosure depth shall not exceed 72 in."})
    assert near and "Enclosure depth" in near.quote
    assert matcher.related_line(deps, "subA.pdf", {"text": "Seismic qualification certificate for the assembled lineup"}) is None


def test_another_certificate_does_not_count(deps) -> None:
    from agents.compliance import matcher

    deps.ingest(SPEC)
    deps.ingest("submittals/subA.pdf")
    spec = {"doc_id": "26_13_00_switchgear.pdf", "page": 1, "quote": "seismic qualification certificate"}
    seismic = dict(req_id="q-1", type="certification", operator="present", mandatory=True,
                   text="Seismic qualification certificate", spec_evidence=spec)
    wrong = matcher.RawMatch(**m("q-1", "UL 1558 listing certificate attached as Appendix 1.", 3))
    result = matcher.decide(deps, seismic, wrong, "subA.pdf")
    assert (result["verdict"], result["blocking"], result["submittal_evidence"]) == ("missing", True, None)
    listing = {**seismic, "spec_evidence": {**spec, "quote": "Switchgear shall be listed to UL 1558."}}
    right = matcher.RawMatch(**m("q-1", "Listed to UL 1558.", 1))
    assert matcher.decide(deps, listing, right, "subA.pdf")["verdict"] == "complies"
