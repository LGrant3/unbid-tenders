"""Victorian and Tasmanian government tenders marked "Not Awarded".

Both states publish the status but no reason, so these can never count as "no bids". Only public list pages are
read. Victoria's robots.txt closes its tender pages to robots, so the site links people to them without the
Scout opening them.

python -m scout.lists
"""

import re
from collections import Counter
from datetime import datetime

from .common import FIRST_YEAR
from .fetch import Portal
from .portals import SAME_JOB, clean, overlap, save, soup_of

VIC, TAS = "https://www.tenders.vic.gov.au", "https://www.tenders.tas.gov.au"
SINCE = f"{FIRST_YEAR}-01-01"
MAX_PAGES = 60
# Nothing was ever going to be awarded.
SKIP = re.compile(
    r"request for information|\brfi\b|advanced? tender notice|draft for comment|pre-?qualif|\bdisposal\b"
    r"|\bsale of\b|market sounding",
    re.I,
)


def vic_rows(html):
    out = []
    for tr in soup_of(html).select("tr[data-tender-code]"):
        number, status = tr["data-tender-code"], clean(tr.select_one(".tender-row-state"))
        link = tr.select_one("a.tenderRowTitle")
        details = "\n".join(clean(s) for s in tr.select("span.line-item-detail"))
        issuer = re.search(r"Issued by: (.+)", details)
        day = re.search(r"\d{1,2} \w+ \d{4}", clean(tr.select_one(".closing_date")))
        tender_id = re.search(r"id=(\d+)", link["href"]) if link else None
        if not (issuer and day and tender_id):
            continue
        kind = clean(tr.select_one(".tender-code-state")).replace(number, "", 1).replace(status, "", 1)
        out.append(
            {
                "number": number,
                "title": clean(link),
                "buyer": issuer[1].strip(" &"),
                "kind": kind.strip(),
                "status": status,
                "id": int(tender_id[1]),
                "closed": datetime.strptime(day[0], "%d %B %Y").date().isoformat(),
            }
        )
    return out


def vic(portal, status):
    """Every tender with this status that closed since SINCE. The list is newest first."""
    found = {}
    for page in range(1, MAX_PAGES + 1):
        html = portal.read("/tender/search", params={"tenderState": status, "page": page})
        new = {t["id"]: t for t in vic_rows(html) if t["id"] not in found}
        found |= new
        if not new or max(t["closed"] for t in new.values()) < SINCE:
            break
    return [t for t in found.values() if t["closed"] >= SINCE]


def tas(portal, path, kind, status):
    """Every tender on one Tasmanian list."""
    out, closed = [], None
    for tr in soup_of(portal.read(path)).find_all("tr"):
        heading = re.search(r"Closed: (\d\d/\d\d/\d{4})", clean(tr))
        if heading and not tr.find("a"):
            closed = datetime.strptime(heading[1], "%d/%m/%Y").date().isoformat()
            continue
        cells = tr.find_all("td", recursive=False)
        for a in tr.find_all("a", href=re.compile(rf"^/{kind}/Details/\d+$")):
            named = re.match(r"(.*?)\s*\(([^()]*)\)\s*$", clean(a))
            tender_id = int(a["href"].rsplit("/", 1)[1])
            out.append(
                {
                    "number": named[2].strip() if named else str(tender_id),
                    "title": named[1] if named else clean(a),
                    "buyer": clean(cells[1]) if len(cells) > 1 else "",
                    "status": status,
                    "id": tender_id,
                    "closed": closed,
                    "path": a["href"],
                }
            )
    return out


def best_match(tender, others):
    """The live or awarded tender that looks most like this one, if any does."""
    alike = [(overlap(tender["title"], o["title"]), o) for o in others]
    alike = [(s, f"{o['status']} {o['number']} {o['title'][:90]}") for s, o in alike if s >= SAME_JOB]
    return max(alike)[1] if alike else None


def record(state, tender, url, match, tally):
    government = {"VIC": "Victorian", "TAS": "Tasmanian"}[state]
    the = "The " if state == "TAS" and tender["buyer"].startswith("Department") else ""
    status = save(
        state=state,
        buyer=tender["buyer"],
        number=tender["number"],
        title=tender["title"],
        closed=tender["closed"],
        summary=f"{the}{tender['buyer']} closed this tender without awarding it. "
        f"The {government} Government's tender list gives no reason.",
        quote="Not Awarded",
        url=url,
        verdict="not_awarded",
        match=match,
    )
    tally[f"{state} {status}"] += 1
    if status == "review":
        print("CHECK", state, tender["number"], tender["buyer"], "|", tender["title"][:80], "|", match or "")


def victoria(tally):
    with Portal(VIC) as portal:
        dead = [t for t in vic(portal, "NOT_AWARDED") if t["status"] == "Not Awarded"]
        if not dead:
            raise SystemExit("Victoria's list came back empty. The page has probably changed.")
        live = [
            t for s in ("OPEN", "CLOSED", "AWARDED") for t in vic(portal, s) if not SKIP.search(t["kind"])
        ]
    for t in dead:
        if SKIP.search(f"{t['kind']} {t['title']}"):
            continue
        newer = [o for o in live if o["id"] > t["id"] and o["buyer"] == t["buyer"]]
        record("VIC", t, f"{VIC}/tender/view?id={t['id']}", best_match(t, newer), tally)


def tasmania(tally):
    with Portal(TAS) as portal:
        dead = tas(portal, "/ClosedForBids/List/NotAwarded/ClosedDate", "ClosedForBids", "Not Awarded")
        if not dead:
            raise SystemExit("Tasmania's list came back empty. The page has probably changed.")
        live = [
            *tas(portal, "/OpenForBids/List/Public/ClosingDate", "OpenForBids", "Open"),
            *tas(portal, "/ClosedForBids/List/Closed/ClosedDate", "ClosedForBids", "Closed"),
            *tas(portal, "/ContractAwarded/List/DateAwarded", "ContractAwarded", "Awarded"),
        ]
        for t in dead:
            if not t["closed"] or t["closed"] < SINCE or SKIP.search(f"{t['title']} {t['number']}"):
                continue
            notice = clean(soup_of(portal.read(t["path"])))
            if "Procurement Method Request for Information" in notice:
                continue
            newer = [o for o in live if o["status"] == "Awarded" or o["id"] > t["id"]]
            record("TAS", t, TAS + t["path"], best_match(t, newer), tally)


def main():
    tally = Counter()
    victoria(tally)
    tasmania(tally)
    print(dict(tally))


if __name__ == "__main__":
    main()
