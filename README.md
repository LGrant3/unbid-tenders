# Unbid Tenders

[![Checks](https://github.com/LGrant3/unbid-tenders/actions/workflows/checks.yml/badge.svg)](https://github.com/LGrant3/unbid-tenders/actions/workflows/checks.yml)

**[Open the live site](https://lgrant3.github.io/unbid-tenders/)**

Australian governments regularly put work out to tender and get no bids, or get bids and award nothing. The record of that is buried in meeting minutes, tender registers and state portals. This project finds those tenders and lists them on one free, searchable page.

Built by Liam Grant.

## How it works

```mermaid
flowchart LR
    A[Council minutes<br>and registers] --> B[Scan<br>plain code]
    B --> C[Read and check<br>Claude]
    C --> D[Investigate<br>agent]
    P[State portals] --> E
    D --> E[Approve<br>a person]
    E --> F[Publish<br>static site]
```

| Stage | What happens | Code |
|---|---|---|
| Scan | Plain code reads each site and keeps only passages like "no tenders were received". No model is used, so it costs nothing | `scout.scan` |
| Read and check | One Claude model reads each passage. A second judges it without seeing the first answer. They must agree | `scout.judge` |
| Investigate | An agent browses that council's own site to find the closing date, and whether the work has since been awarded | `scout.investigate` |
| State portals | These records state the outcome outright, so code reads them and no model is needed | `scout.qbuild`, `scout.nt`, `scout.lists` |
| Approve | A person looks at every change before it goes live | |
| Publish | Every field is checked, then the site is rebuilt | `scout.publish` |

It is refreshed weekly by hand. Claude does the reading, checking and investigating in a chat session, and `scout.handoff` puts its answers through the same code checks. The API versions of those stages are in the repository but haven't been used for the live list.

## What keeps it honest

- **No quote, no listing.** Every finding carries the source's exact words, and code confirms they are in the document.
- **Unknown is an answer.** "Since awarded" needs the same proof. Without it, the status stays unknown.
- **Cheap work first.** Plain code cut about 5,600 PDFs down to 309 short passages. Of those, 76 were recent tenders that failed, 68 were real but too old, and 165 were false alarms.
- **Measured.** On 132 test passages, keyword search was right 21 of the 51 times it said "no bids". That gap is why a model reads each one. Claude labelled the test set, so it is a guide and not an independent benchmark. The cases that fooled simpler approaches are in [`evals/TRAPS.md`](evals/TRAPS.md).
- **Polite.** The scanner names itself, obeys robots.txt, crawl delays and "no AI input" signals, and reads one page at a time per site. Sites that refuse robots are left alone.

## Results

As of 23 December 2026:

| | |
|---|---|
| Listed as not awarded, past 12 months | 76 |
| Of those, drew no bids at all | 15 |
| Councils whose minutes or registers were read | 356 of 537 |
| Other public bodies scanned, such as water utilities and ports | 90 |

**It isn't complete.** 108 councils, including most of South Australia, refused robots or couldn't be reached. Another 73 opened, but without readable minutes. The gaps are listed in [`data/not_covered.json`](data/not_covered.json) and [`data/agencies_not_covered.json`](data/agencies_not_covered.json).

| State portal | What it shows | Used |
|---|---|---|
| QLD, QBuild | The reason each tender was cancelled | Yes |
| NT | Every bidder, or "No Tenders Received" | Yes |
| VIC, TAS | "Not Awarded", with no reason | Not-awarded list only |
| ACT, SA, QTenders, NSW, WA, AusTender | Nothing usable, needs a login, or closed to robots | No |

## Security

The live site is static files with no server, database, accounts, cookies, tracking or third-party requests. The scanner treats everything it reads as hostile. [`SECURITY.md`](SECURITY.md) covers the risks, what stops them and what remains.

## Run it

Needs Python 3.13 and `pdftotext` (from poppler-utils).

```sh
pip install --require-hashes -r requirements.txt
python -m pytest

python -m scout.scan --only Mingenew      # one council. Add --verbose for a line per site
python -m scout.handoff show              # passages waiting to be judged
python -m scout.handoff take answers.json # put the verdicts through the checks

python -m scout.publish                   # build the list
python -m http.server --directory site    # see it at localhost:8000
```

To judge through the API instead, set `ANTHROPIC_API_KEY` and run `python -m scout.judge`, then `python -m scout.investigate`. Each stops at US$0.50 a run, or at `MAX_USD_PER_RUN`.

| Folder | What's in it |
|---|---|
| `scout/` | The pipeline |
| `site/` | The page |
| `data/` | Sources, findings, and what has already been read |
| `evals/` | The test passages and scorer |
| `tests/` | Tests, including hostile pages, links and files |
