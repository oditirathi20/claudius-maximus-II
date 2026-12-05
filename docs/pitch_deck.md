# Bid Leveler — Pitch Deck

## Slide 1: Title
**Bid Leveler**
Automated bid comparison for civil engineering procurement

## Slide 2: Problem
Teams compare dozens of bids by hand, and one missed exclusion can cost weeks and millions. Bids for the same package almost never cover identical scope, so the cheapest number is often not the cheapest bid.

## Slide 3: Solution
Map every vendor bid onto a common scope checklist, find hidden exclusions and commercial red flags with verbatim evidence, re-price all bids onto the same scope, and show how the ranking changes.

## Slide 4: How It Works
1. Ingest bids via spec section(s), 3 to 5 bids (PDF/text), equipment type, optional budget and need-by date, optional adder assumptions.
2. Baseline checklist from `checklist_baseline/<equipment_type>.yaml`.
3. Spec rows from the spec: extract requirements (ratings, standards, accessories, certifications, testing, documentation) as additional rows.
4. Map each bid to each row. LLM reads relevant pages and returns status + quote + page; code verifies the quote.
5. Re-price all bids onto the same scope.
6. Ranking before vs after leveling; recommendation with reasons.

## Slide 5: Example
**Before leveling:** Bid B is cheapest by quote ($1,100,000)
**After leveling:** Bid A is cheapest by leveled total ($1,092,000)
Bid B was missing startup/commissioning and freight, costing $66,000 in adders.

## Slide 6: Benefits
- **Accuracy:** Every claim has verified evidence; zero fabricated quotes
- **Speed:** Automated comparison of 3-5 bids in minutes
- **Transparency:** Clear assumptions, ranked output, human-in-the-loop for conflicts

## Slide 7: Demo
Watchdog simulation: Silent vendor scenario
- Award → Status request → Reminder → Escalation → Approval request
- No auto-award when no bid is perfect
- Idempotent: crash and resume with zero duplicates

## Slide 8: Roadmap
- Q1: Generalization tests (Project Beta)
- Q2: Five-bid comparison
- Q3: Full production deployment

## Slide 9: Team
- Person A: Compliance checker, conductor, watchdog
- Person B: Bid leveling, MCP server, eval metrics

## Slide 10: Contact
Email: [your-email@example.com]
Website: [your-website.com]
