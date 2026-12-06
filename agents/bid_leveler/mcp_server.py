"""Bid Leveler tools: checklist, mapping, leveling, clarifications, explanation.

Everything is read from the project's own documents (KAYA_PROJECT_DIR). The
model reads the bids; code verifies quotes, extracts commercial terms, prices
the adders and ranks. Adders are assumptions, never quoted facts.
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

from common.docstore import DocStore
from common.schemas import Evidence, Finding

from agents.bid_leveler import checklist as checklist_mod
from agents.bid_leveler import mapper, pricing, ranking, state
from agents.bid_leveler.commercial import extract_commercial, parse_warranty
from agents.bid_leveler.models import Adder, Recommendation, RepricedBid
from agents.bid_leveler.redflags import BidContext, make_finding, run_red_flags
from agents.bid_leveler.result import build_result

HERE = Path(__file__).resolve().parent
NO_PRICE = "No total price could be found. A bid needs a line such as 'TOTAL: 1,234,567' (or a price table) so it can be compared."


def _project() -> Path:
    return Path(os.getenv("KAYA_PROJECT_DIR", "data/project_alpha")).resolve()


def _ingest(store: DocStore, ref: str) -> str:
    """Ingest a document given as a project-relative path or a file name."""
    root = _project()
    target = (root / ref).resolve()
    if not target.is_file():
        name = Path(ref).name if Path(ref).suffix else f"{Path(ref).name}.pdf"
        matches = sorted(p for p in root.rglob(name) if p.is_file())
        if not matches:
            raise FileNotFoundError(f"document not found in project: {ref}")
        target = matches[0]
    if not target.is_relative_to(root):
        raise ValueError(f"path is outside the project folder: {ref}")
    return store.ingest(str(target))


def _as_of() -> date:
    """Assumed order date for validity and lead-time arithmetic."""
    text = os.getenv("KAYA_AS_OF", "")
    return date.fromisoformat(text) if text else date.today()


def _assumptions(equipment_type: str) -> list[dict]:
    folder = HERE / "assumptions"
    path = folder / f"{equipment_type}.yaml"
    return pricing.load_assumptions(path if path.exists() else folder / "assumptions.yaml")


def _spec_warranty(store: DocStore, spec_ids: list[str]) -> float | None:
    for doc_id in spec_ids:
        for page in range(1, store.page_count(doc_id) + 1):
            for line in store.get_page(doc_id, page).splitlines():
                if "warrant" in line.lower():
                    parsed = parse_warranty(line)
                    unit = getattr(parsed.value, "unit", "")
                    if unit.startswith(("month", "year")):
                        return float(parsed.value.amount) * (12 if unit.startswith("year") else 1)
    return None


def build_checklist(job_id: str, spec_doc_ids: list[str], equipment_type: str) -> dict:
    """Baseline rows for the equipment type plus verified rows from the spec."""
    store = DocStore(str(_project()))
    doc_ids = [_ingest(store, ref) for ref in spec_doc_ids]
    return checklist_mod.build_checklist(job_id, doc_ids, equipment_type, store=store)


def map_bid(job_id: str, bid_doc_id: str, checklist_id: str) -> dict:
    """Map one bid onto a saved checklist."""
    store = DocStore(str(_project()))
    doc_id = _ingest(store, bid_doc_id)
    saved = state.load_checklist(job_id, checklist_id)
    result = mapper.map_bid(store, job_id, Path(doc_id).stem, doc_id, saved)
    state.save_map(result)
    return result.model_dump(mode="json")


def _price(bid_id: str, quoted: float, bid_map, rows: dict, assumptions: list[dict], currency: str = "USD") -> RepricedBid:
    required = [r for r in rows.values() if r.required]
    status = {r.row_id: bid_map.rows[r.row_id].status for r in required}
    priced = pricing.level_bids(
        [{"bid_id": bid_id, "quoted_price": quoted, "rows": {k: {"status": v} for k, v in status.items()}}],
        [a for a in assumptions if a["row_id"] in status],
    )[0]
    adders = [
        Adder(
            row_id=a["row_id"], amount=a["amount"], amount_type="percent_of_quoted",
            assumption=f"{rows[a['row_id']].label}: {a['basis']} ({status[a['row_id']]})", source="assumption",
        )
        for a in priced["adders"]
    ]
    excluded = [k for k, v in status.items() if v == "excluded"]
    covered = {a.row_id for a in adders}
    unpriced = [k for k in excluded if k not in covered]
    return RepricedBid(
        bid=bid_id, quoted=quoted, adders=adders, leveled_total=priced["leveled_total"], currency=currency,
        excluded_rows=excluded, unclear_rows=[k for k, v in status.items() if v in ("unclear", "conflicting")],
        unpriced_rows=unpriced, needs_human=bool(unpriced),
    )


def level_bids(
    job_id: str,
    bid_ids: list[str],
    spec_doc_ids: list[str] | None = None,
    equipment_type: str = "switchgear",
    need_by: str | None = None,
    assumptions: list[dict] | None = None,
) -> dict:
    """Map every bid, flag risks, re-price on common scope and rank before/after."""
    if not 1 <= len(bid_ids) <= 5:
        raise ValueError(f"expected 1 to 5 bids, got {len(bid_ids)}")
    store = DocStore(str(_project()))
    spec_ids = [_ingest(store, ref) for ref in (spec_doc_ids or [])]
    built = checklist_mod.build_checklist(job_id, spec_ids, equipment_type, store=store)
    saved = state.load_checklist(job_id, built["checklist_id"])
    rows = {r.row_id: r for r in saved.rows}
    rules = assumptions or _assumptions(equipment_type)
    as_of, needed = _as_of(), date.fromisoformat(need_by) if need_by else None
    warranty = _spec_warranty(store, spec_ids)

    maps, repriced, findings, quoted_bids, skipped = {}, [], [], [], []
    for ref in bid_ids:
        doc_id = _ingest(store, ref)
        bid_id = Path(doc_id).stem
        terms = extract_commercial(doc_id, store, as_of)
        price = terms.price.value
        if not isinstance(price, (int, float)):
            # Without a price there is nothing to compare: set the bid aside, say so, carry on.
            skipped.append({"bid": bid_id, "reason": NO_PRICE})
            continue
        bid_map = mapper.map_bid(store, job_id, bid_id, doc_id, saved)
        _apply_terms(store, doc_id, bid_map, terms, warranty, rows)
        state.save_map(bid_map)
        maps[bid_id] = bid_map
        money_code = str(terms.currency.value or "USD").upper()[:3]
        repriced.append(_price(bid_id, float(price), bid_map, rows, rules, money_code if money_code.isalpha() else "USD"))
        quoted_bids.append({"bid_id": bid_id, "quoted_price": float(price)})
        window = int(os.getenv("KAYA_AWARD_WINDOW_DAYS", "45"))
        context = BidContext(need_by=needed, order_date=as_of, spec_warranty_months=warranty, award_window_days=window)
        lead = terms.lead_time_days.value
        for flag in run_red_flags(store, doc_id, context):
            late = flag.finding_id.startswith("rf-lead_time")
            findings.append(flag.model_copy(update={
                # The cross-check needs the lead time itself, not the overrun.
                "lead_time_days": lead if late else flag.lead_time_days,
                "finding_id": f"{bid_id}-{flag.finding_id}", "vendor": bid_id, "specialist": "bid_leveler",
                "summary": f"{bid_id}: {flag.summary}",
                "assumptions": list(flag.assumptions) + [f"order date assumed {as_of.isoformat()}", f"award expected within {window} days"],
            }))
        field = terms.lead_time_days
        if field.value and field.quote and not any(f.finding_id.startswith(f"{bid_id}-rf-lead_time") for f in findings):
            arrival = as_of + timedelta(days=int(field.value))
            late = needed is not None and arrival > needed
            summary = (f"Delivery {arrival.isoformat()} ({int(field.value)} days after the assumed order date)"
                       + (f", {(arrival - needed).days} days after the need-by date {needed.isoformat()}" if late else ""))
            note = make_finding(store, doc_id, "lead_time", "risk" if late else "info", summary, [(field.page, field.quote)],
                                action="Ask the vendor to confirm or accelerate delivery." if late else None)
            findings.append(note.model_copy(update={
                "finding_id": f"{bid_id}-{note.finding_id}", "vendor": bid_id, "specialist": "bid_leveler",
                "summary": f"{bid_id}: {summary}", "lead_time_days": int(field.value),
                "assumptions": [f"order date assumed {as_of.isoformat()}"],
            }))

    if not repriced:
        raise ValueError("None of the bids has a readable total price, so there is nothing to compare. " + NO_PRICE)
    state.save_repriced(job_id, repriced)
    priced = [{"bid_id": r.bid, "leveled_total": r.leveled_total} for r in repriced]
    before = ranking.rank_bids(quoted_bids, "quoted_price")
    after = ranking.rank_bids(priced, "leveled_total")
    advice = ranking.recommend(priced, before, after)
    questions = {bid_id: _questions(bid_map, rows) for bid_id, bid_map in maps.items()}
    for r in repriced:
        if r.bid == after[0] and r.unpriced_rows:
            names = ", ".join(rows[k].label for k in r.unpriced_rows)
            advice["reasons"].append(f"{r.bid} excludes items with no assumed price ({names}), so its leveled total is a floor")
            advice["needs_human"] = True
    result = build_result(
        checklist=saved, maps=maps, findings=findings, repriced=repriced, rankings=(before, after),
        recommendation=Recommendation(**advice), clarifications=questions,
    )
    state.save_result(job_id, result)
    return {"job_id": job_id, **result.model_dump(mode="json"), "skipped": skipped}


def _apply_terms(store: DocStore, doc_id: str, bid_map, terms, spec_warranty: float | None, rows: dict) -> None:
    """Where code can read a commercial term, it overrides the model's row."""

    def put(word: str, field, status: str, why: str) -> None:
        # Rows are found by their label, so every equipment type's list works.
        row_id = next((k for k, r in rows.items() if r.source == "baseline" and word in r.label.lower()), None)
        if row_id not in bid_map.rows or not field.quote or field.page is None:
            return
        if mapper.verify(Evidence(doc_id=doc_id, page=field.page, quote=field.quote), store).verified:
            bid_map.rows[row_id] = mapper.from_terms(doc_id, status, field.page, field.quote, why)

    if terms.freight.value in ("delivered", "excluded"):
        put("freight", terms.freight, "included" if terms.freight.value == "delivered" else "excluded", "from the delivery term")
    if terms.taxes.value and any(t.amount for t in terms.taxes.value):
        put("tax", terms.taxes, "included", "tax is itemised in the quoted total")
    for word, field in (("validity", terms.validity_date), ("payment", terms.payment_milestones), ("lead time", terms.lead_time_days)):
        if field.value:
            put(word, field, "included", "the term is stated")
    if terms.escalation.value:
        put("escalation", terms.escalation, "excluded", "the price is not firm: an escalation clause applies")
    months = terms.warranty_months.value
    if spec_warranty and months and months < spec_warranty:
        # A shorter warranty is not the warranty that was asked for.
        put("warranty", terms.warranty_months, "excluded", f"{months} months offered, spec asks {spec_warranty:g}")


def _questions(bid_map, rows: dict) -> list[str]:
    """Questions quoting the bid's own wording, for rows not clearly included."""
    out = []
    for row_id, result in bid_map.rows.items():
        if result.status == "included" or not rows[row_id].required:
            continue
        ev = result.evidence[0] if result.evidence else None
        label = rows[row_id].label
        if ev and ev.kind == "verbatim":
            ask = "is excluded" if result.status == "excluded" else "is unclear"
            out.append(f"{label} {ask}: you wrote \"{ev.quote.strip()}\" (page {ev.page}). Please confirm and price it.")
        else:
            out.append(f"{label}: we found no mention in your bid. Is it included?")
    return out


def draft_clarifications(job_id: str, bid_id: str) -> dict:
    """Clarification questions for one bid from the saved leveling result."""
    result = state.load_result(job_id)
    return {"job_id": job_id, "bid_id": bid_id, "questions": result.clarification_questions.get(bid_id, [])}


def explain_ranking(job_id: str) -> dict:
    """Plain-language account of the leveled ranking, with every adder labelled."""
    result = state.load_result(job_id)
    by_bid = {r.bid: r for r in result.repriced}
    lines = [f"Ranking by quoted price: {', '.join(result.ranking_before)}.",
             f"Ranking after leveling: {', '.join(result.ranking_after)}."]
    for bid in result.ranking_after:
        r = by_bid[bid]
        adders = "; ".join(f"{a.assumption} +{a.amount:,.0f}" for a in r.adders) or "no adders"
        lines.append(f"{bid}: quoted {r.quoted:,.0f}, leveled {r.leveled_total:,.0f} [{adders}].")
    return {"job_id": job_id, "explanation": "\n".join(lines)}
