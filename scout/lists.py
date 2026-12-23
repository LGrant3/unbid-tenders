"""Tasmanian and Victorian government tenders marked "Not Awarded". Both states publish the status but no reason, so these can never count as "no bids".

python -m scout.lists
Only public list pages are read. Victoria's robots.txt closes its tender pages to robots, so the site links people to them without the Scout opening them.
"""
import re, time
from datetime import datetime
import httpx
from bs4 import BeautifulSoup
from .fetch import UA
from .portals import overlap, save

VIC, TAS = "https://www.tenders.vic.gov.au", "https://www.tenders.tas.gov.au"
SKIP = re.compile(r"request for information|\brfi\b|advanced? tender notice|draft for comment|pre-?qualif|\bdisposal\b|\bsale of\b|market sounding", re.I)      # nothing was ever going to be awarded
clean = lambda x: re.sub(r"\s+", " ", x.get_text(" ") if x else "").strip()

def vic_rows(html):
    out = []
    for tr in BeautifulSoup(html, "lxml").select("tr[data-tender-code]"):
        a, issuer = tr.select_one("a.tenderRowTitle"), re.search(r"Issued by: (.+)", "\n".join(clean(s) for s in tr.select("span.line-item-detail")))
        day = re.search(r"\d{1,2} \w+ \d{4}", clean(tr.select_one(".closing_date")))
        kind = clean(tr.select_one(".tender-code-state")).replace(tr["data-tender-code"], "", 1).replace(clean(tr.select_one(".tender-row-state")), "", 1).strip()
        if a and issuer and day: out.append({"number": tr["data-tender-code"], "title": clean(a), "buyer": issuer[1].strip(" &"), "kind": kind, "status": clean(tr.select_one(".tender-row-state")),
                                             "id": int(re.search(r"id=(\d+)", a["href"])[1]), "closed": datetime.strptime(day[0], "%d %B %Y").date().isoformat()})
    return out

def vic(c, state, since):
    out, page = [], 1
    while page <= 60:
        r = c.get(f"{VIC}/tender/search", params={"tenderState": state, "page": page}); r.raise_for_status(); time.sleep(0.4)
        got = [x for x in vic_rows(r.text) if x["id"] not in {y["id"] for y in out}]
        out += got; page += 1
        if not got or max(x["closed"] for x in got) < since: return [x for x in out if x["closed"] >= since]
    return out

def tas(c, path, kind):
    r = c.get(f"{TAS}/{path}"); r.raise_for_status(); time.sleep(0.4); out, closed = [], None
    for tr in BeautifulSoup(r.text, "lxml").find_all("tr"):
        d = re.search(r"Closed: (\d\d/\d\d/\d{4})", clean(tr))
        if d and not tr.find("a"): closed = datetime.strptime(d[1], "%d/%m/%Y").date().isoformat(); continue
        cells = tr.find_all("td", recursive=False)
        for a in tr.find_all("a", href=re.compile(rf"/{kind}/Details/\d+")):
            m = re.match(r"(.*?)\s*\(([^()]*)\)\s*$", clean(a))
            out.append({"title": m[1] if m else clean(a), "number": m[2].strip() if m else None, "buyer": clean(cells[1]) if len(cells) > 1 else "", "closed": closed, "id": int(a["href"].rsplit("/", 1)[1]), "url": TAS + a["href"]})
    return out

def main(since="2025-01-01"):
    tally = {}
    with httpx.Client(headers={"User-Agent": UA}, follow_redirects=True, timeout=60) as c:
        dead = [x for x in vic(c, "NOT_AWARDED", since) if x["status"] == "Not Awarded"]
        if not dead: raise SystemExit("Victoria's list came back empty. The page has probably changed.")
        live = [x for s in ("OPEN", "CLOSED", "AWARDED") for x in vic(c, s, since)]
        for x in dead:
            if SKIP.search(x["kind"] + " " + x["title"]): continue
            newer = [(overlap(x["title"], y["title"]), f"{y['status']} {y['number']} {y['title'][:90]}") for y in live if y["id"] > x["id"] and y["buyer"] == x["buyer"] and overlap(x["title"], y["title"]) >= 0.6 and not SKIP.search(y["kind"])]
            now = save("VIC", x["buyer"], x["number"], x["title"], x["closed"], None, f"{x['buyer']} closed this tender without awarding it. The Victorian Government's tender list gives no reason.", "Not Awarded",
                       f"{VIC}/tender/view?id={x['id']}", max(newer)[1] if newer else None, "not_awarded"); tally["VIC " + now] = tally.get("VIC " + now, 0) + 1
            print("VIC", now, x["closed"], x["buyer"], "|", x["title"], "|", max(newer)[1] if newer else "")
        dead = tas(c, "ClosedForBids/List/NotAwarded/ClosedDate", "ClosedForBids")
        if not dead: raise SystemExit("Tasmania's list came back empty. The page has probably changed.")
        live = [(w, y) for w, p, k in (("Open", "OpenForBids/List/Public/ClosingDate", "OpenForBids"), ("Closed", "ClosedForBids/List/Closed/ClosedDate", "ClosedForBids"), ("Awarded", "ContractAwarded/List/DateAwarded", "ContractAwarded")) for y in tas(c, p, k)]
        for x in dead:
            if not x["closed"] or x["closed"] < since or SKIP.search(f"{x['title']} {x['number']}"): continue
            notice = clean(BeautifulSoup(c.get(x["url"]).text, "lxml")); time.sleep(0.3)
            if re.search(r"Procurement Method Request for Information", notice): continue
            newer = [(overlap(x["title"], y["title"]), f"{w} {y['number']} {y['title'][:90]}") for w, y in live if (w == "Awarded" or y["id"] > x["id"]) and overlap(x["title"], y["title"]) >= 0.6]
            now = save("TAS", x["buyer"], x["number"] or str(x["id"]), x["title"], x["closed"], None, f"{'The ' if x['buyer'].startswith('Department') else ''}{x['buyer']} closed this tender without awarding it. The Tasmanian Government's tender list gives no reason.", "Not Awarded", x["url"], max(newer)[1] if newer else None, "not_awarded")
            tally["TAS " + now] = tally.get("TAS " + now, 0) + 1
            print("TAS", now, x["closed"], x["buyer"], "|", x["title"], "|", max(newer)[1] if newer else "")
    print(tally)

if __name__ == "__main__": main()
