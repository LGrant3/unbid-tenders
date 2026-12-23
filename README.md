# Unbid Tenders

Australian councils advertise work that sometimes gets **no bids at all**. The record of that is buried in tender registers and meeting minutes. This project finds those jobs and lists them on one free page.

## How it works

| Stage | What does it | Uses tokens? |
|---|---|---|
| 1. Scan | Plain code reads each council's register and minutes, skips anything unchanged, and keeps only passages like "no tenders were received" | No |
| 2. Read | Claude Haiku 5.5 reads each passage once and fills in a fixed form | A little |
| 3. Check | Claude Sonnet 5.6 judges the same passage without seeing the first answer. Code confirms the quote is really in the source | Only for likely finds |
| 4. Investigate | An agent browses that council's own site for the closing date and whether the work has since been awarded | Only for agreed finds |
| 5. Approve | A person approves each finding, with its quote and source, before it goes live | No |
| 6. Publish | The site rebuilds from approved files | No |

## Results so far (23 December 2026, all states)

- **537 councils on the list.** 356 had their minutes or tender registers read, 73 opened but only as web pages, and 108 refused automated visitors. Refusals are respected, not worked around. Most of South Australia (61 councils) refuses, so that state is barely covered. `data/not_covered.json` names every gap.
- About 5,600 PDFs and 9,000 web pages were read with no model calls. That came down to 299 short passages for Claude to judge.
- **20 council tenders had really drawn no bids.** Eight have since been awarded, two were re-advertised, and two are being settled with named suppliers. The other eight are listed.
- The state portals added 17 more no-bid tenders. Ten had been re-advertised or awarded, and seven are listed.
- On the Western Australian test set, keyword search alone was right 21 times out of 51 when it said "no bids". That gap is why a model reads each passage.
- That test set is in `evals/`: 132 passages, read and labelled by Claude in a chat session. It can only measure passages the scan found, so it says nothing about tenders the scan missed. `evals/TRAPS.md` lists the cases that fooled simpler approaches.

## State government portals

| Portal | Says when there were no bids? | Used |
|---|---|---|
| QLD: QBuild eTender | Yes. Its cancelled list prints the reason, such as "No offers received" | Yes, `scout.qbuild` |
| NT: Quotations and Tenders Online | Yes. The closing list says "No Tenders Received" | Yes, `scout.nt` |
| VIC, TAS | Only "Not Awarded", with no reason | Only for the "not awarded" list, `scout.lists` |
| ACT | Has a "Not Awarded" status, but its search returned nothing | No |
| SA | The tender list needs a login | No |
| QLD: QTenders | Its robots.txt closes the data feed to automated visitors | No |
| NSW, WA, AusTender | Unknown. They block automated visitors. AusTender's open data service was checked too, but it only holds signed contracts | No |

These two records state the answer outright, so plain code reads them and no model is needed. If a newer job looks similar, the listing is held back until a person checks it.

## Water utilities and other public bodies

`python -m scout.scan --agencies` covers 90 more bodies: water utilities, ports, energy companies, county councils and regional waste groups. Another 42 refused or could not be reached (`data/agencies_not_covered.json`).

Most publish no outcome at all. Sydney Water runs tenders through Ariba, Hunter Water and several others through TenderLink, and Gladstone's port and water bodies through VendorPanel, and those portals don't show the public who bid or whether anything was awarded. Two groups do show it: Victorian bodies on the state portal (`scout.lists`), and county and regional councils, which follow local government tender rules and publish minutes.

## The two lists

**No bids** needs the buyer's own record to say nobody bid. **Not awarded** is wider: it holds every no-bid tender, plus tenders where bids came in but none was accepted. Both lists cover the past 12 months. If the buyer is negotiating directly with a supplier, the listing says so. Later council documents were searched for awards and re-tenders, and anything found to be filled, dropped or re-advertised is removed.

## Two ways to run it

**Weekly, by hand (how it runs now).** `scout.scan` (or `--state WA`), then `scout.handoff show`. Claude judges in a chat session, `scout.handoff take` runs the same code checks on the answers, and the result is pushed here.

**Unattended.** The same pipeline through the Claude API and GitHub Actions. It is built but switched off: add `ANTHROPIC_API_KEY` and uncomment the schedule in `.github/workflows/scout.yml`.

## Why it can be trusted

- Two models must agree, and disagreement means it isn't listed.
- Every button says what it opens: the tender, a tender register or council minutes, with the page number for long PDFs.
- Every listing carries an exact quote. If the quote isn't in the document, code rejects it.
- "Now awarded" or "re-advertised" needs proof too. Without it the agent must answer "unknown".
- The agent has one read-only tool, locked to the council's own website, and at most 7 turns.
- Spend stops at US$0.50 a stage per run (`MAX_USD_PER_RUN`). Unread passages wait for the next run.
- The scanner obeys robots.txt, crawl delays and "no AI input" signals, identifies itself, and makes one request at a time per council.

## Run it with the API

```
pip install -r requirements.txt        # also needs poppler (pdftotext)
python -m pytest -q                    # free
python -m scout.scan --only Mingenew   # free
export ANTHROPIC_API_KEY=...
python -m scout.judge && python -m scout.investigate && python -m scout.publish
```

Add a council by adding a line to `data/councils.json`.
