# Spec and Submittal Compliance Checker — spec (Person B)

MCP server. Problem from Kaya's brief: engineers check hundreds of supplier documents against the spec line by line, and misses cause rework on site.

## 1. Purpose
Given a spec section and a supplier submittal (or datasheet), produce a per-requirement verdict of `complies | deviates | missing | unclear`, citing BOTH documents, with deterministic checks for anything numeric.

## 2. Inputs and outputs
**Input:** spec doc id(s) + section, submittal doc id(s), optional list of mandatory vs preferred overrides.
**Output (envelope `result`):**
```json
{
  "requirements": [
    {"req_id": "q-021", "text": "Main bus rated 3000 A", "type": "numeric", "value": 3000, "unit": "A",
     "mandatory": true, "spec_evidence": {"doc_id":"spec.pdf","page":12,"quote":"..."}}
  ],
  "results": [
    {"req_id": "q-021", "verdict": "deviates", "submittal_value": 2500, "unit": "A",
     "submittal_evidence": {"doc_id":"sub.pdf","page":3,"quote":"..."},
     "blocking": true, "confidence": 0.9, "explanation": "Rated bus below required"}
  ],
  "summary": {"complies": 41, "deviates": 3, "missing": 2, "unclear": 4, "blocking": 2},
  "certs": [{"name":"Seismic qualification", "required": true, "present": false}],
  "contradictions": [ /* Finding[] */ ]
}
```

## 3. MCP tools
| Tool | Purpose |
|---|---|
| `extract_requirements(spec_doc_id, section)` | atomic, checkable requirements |
| `check_submittal(spec_doc_id, submittal_doc_id)` | full verdict table |
| `get_blocking_deviations(report_id)` | only deviations that block approval |
| `check_single(req_id, submittal_doc_id)` | re-check one row (used by Conductor for conflicts) |

## 4. Pipeline
1. **Ingest** both documents (page-indexed).
2. **Requirement extraction** (`requirements.py`): split spec prose and tables into atomic requirements; tag type (`numeric`, `standard`, `certification`, `feature`, `testing`, `documentation`), unit, tolerance, mandatory/preferred (shall/must vs should/may).
3. **Matching** (`matcher.py`): for each requirement, locate the submittal's stated value (LLM reads candidate pages, returns value + quote + page).
4. **Deterministic checks** (`unit_rules.py`): parse numbers and units, normalize (kW vs kVA, V, A, kA, Hz, mm vs in), compare against tolerance. The LLM extracts the value, **code decides** pass/fail.
5. **Certification check** (`certs.py`): required listings/certificates (e.g. seismic, UL/IEC) present or not.
6. **"Or equal" / substitution detection:** if the submittal offers a substitute for a named product/standard, mark `unclear` + `needs_human` with reasoning.
7. **Contradiction scan** (`contradictions.py`): same attribute stated differently in two places in the submittal.
8. **Verify** every quote from both documents (`verify.py`).
9. **Report** (`report.py`): counts, blocking deviations first.

## 5. Verdict rules
- `complies`: value present, verified evidence, passes deterministic check
- `deviates`: value present and fails check (or contradicts spec)
- `missing`: required item not found after searching the relevant pages (record which pages were searched)
- `unclear`: ambiguous wording, substitution, or low confidence -> `needs_human`
- `blocking = true` when the requirement is mandatory and verdict is `deviates` or `missing`

## 6. Numeric traps to handle
- kW vs kVA (apparent vs real power) and power factor
- Voltage class (480 V vs 600 V rated, nominal vs maximum)
- Short-circuit current rating (kA, duration)
- Imperial vs metric dimensions
- Ranges and "not less than"/"not more than"
- Tolerances and rounding
- Values in tables vs prose

## 7. Edge cases
- Spec references external standards not provided (record as `unclear`, do not guess)
- Submittal covers several models; requirement applies to one
- Spec revisions/addenda
- Scanned or poor-quality PDF
- Optional features priced separately

## 8. Tests
- `test_unit_rules.py`: conversions and comparisons
- Planted-trap recall (traps 3, 4, 5, 10 in `scenarios_and_data.md`)
- No-fabrication test: all verdict quotes pass the verifier
- Re-check consistency: same input twice yields same verdicts

## 9. Definition of done
- Full verdict table with citations from both documents
- kW/kVA and missing-certification traps caught
- Blocking deviations clearly separated
- Low-confidence items go to `needs_human`, not guessed
- Callable as MCP server; used by the Conductor on the leading bids
