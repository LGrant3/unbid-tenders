"""QBuild eTender (Queensland Government building work). Its public cancelled list prints the reason, such as "No offers received".

python -m scout.qbuild
"""
import re, time
from datetime import datetime
import httpx
from bs4 import BeautifulSoup
from .fetch import UA
from .portals import overlap, save, similar

BASE = "https://etender.hpw.qld.gov.au/public/"
NONE = re.compile(r"\b(?:no|nil|zero|0)\s+(?:\w+\s+){0,2}?(?:offers?|tenders?|bids?|responses?|submissions?|quotes?|quotations?|tenderers?|tender offers?)\b", re.I)
NOT_NONE = re.compile(r"conforming|suitable|acceptable|compliant|longer|valid|no tenders? (?:was|were|will be|to be)?\s*(?:accepted|awarded)", re.I)

FAILED = [(re.compile(r"withdr[ae]w", re.I), "Every supplier that made an offer withdrew it, so QBuild cancelled the tender."),
          (re.compile(r"value for money|higher than|viable option|pricing received outside", re.I), "QBuild received offers but cancelled the tender because of price or value.")]

def failed(reason):
    """Offers came in, but none worked out. Cancellations for age, scope or a client's change of mind are left out."""
    return None if re.search(r"^\s*tender withdrawn\s*$", reason, re.I) else next((text for p, text in FAILED if p.search(reason)), None)

def form(soup):
    return {i["name"]: i.get("value", "") for i in soup.find_all("input", {"type": "hidden"}) if i.get("name")}

def rows(soup):
    grid = soup.find(id=re.compile("gvTenders$")); out = {}
    for a in grid.find_all("a", href=re.compile(r"TenderDetailsCancelled\.aspx\?tid=\d+")) if grid else []:
        tid = re.search(r"tid=(\d+)", a["href"])[1]; r = out.setdefault(tid, {"tid": tid, "links": [], "tr": None}); r["links"].append(a.get_text(" ", strip=True))
        tr = a.find_parent("tr")
        while tr is not None and tr.find_parent("table") is not grid: tr = tr.find_parent("tr")
        r["tr"] = tr
    for r in out.values():
        r["text"] = re.sub(r"\s+", " ", r.pop("tr").get_text(" ")).strip()
        r["number"], r["title"] = r["links"][0], r["links"][-1]; del r["links"]
        m = re.search(r"Reason:\s*(.*?)\s*Date:\s*(\d{1,2}/\d{1,2}/\d{4})", r["text"])
        r["reason"], r["cancelled"] = (m[1], datetime.strptime(m[2], "%d/%m/%Y").date().isoformat()) if m else ("", None)
    return list(out.values())

def listing(c, name, read):
    """Every page of one public list. read(soup) returns {tid: item}."""
    url, found, page = f"{BASE}TendersListing{name}.aspx", {}, 1
    r = c.get(url); r.raise_for_status(); soup = BeautifulSoup(r.text, "lxml")
    while True:
        new = {k: v for k, v in read(soup).items() if k not in found}; found.update(new)
        if not new or f"Page${page + 1}'" not in str(soup).replace("&#39;", "'"): return found
        page += 1; time.sleep(0.4)
        data = {**form(soup), "__EVENTTARGET": "ctl00$ContentPlaceHolder1$gvTenders", "__EVENTARGUMENT": f"Page${page}"}
        for s in soup.find_all("select"):      # keep the filters exactly as the page set them
            o = s.find("option", selected=True) or s.find("option")
            if s.get("name") and o: data[s["name"]] = o.get("value", o.get_text())
        r = c.post(url, data=data); r.raise_for_status(); soup = BeautifulSoup(r.text, "lxml")

def titles(soup):
    return {re.search(r"tid=(\d+)", a["href"])[1]: a.get_text(" ", strip=True) for a in soup.find_all("a", href=re.compile(r"tid=\d+")) if len(a.get_text(strip=True)) > 14}

def no_offers(reason):
    return bool(NONE.search(reason)) and not NOT_NONE.search(reason)

def main():
    with httpx.Client(headers={"User-Agent": UA}, follow_redirects=True, timeout=90) as c:
        cancelled = listing(c, "Cancelled", lambda s: {r["tid"]: r for r in rows(s)})
        if not cancelled: raise SystemExit("The cancelled list came back empty. The page has probably changed.")
        others = {tid: (where, t) for where in ("Current", "UnderReview", "Accepted") for tid, t in listing(c, where, titles).items()}
        hits = [r for r in cancelled.values() if no_offers(r["reason"])]
        for r in hits + [r for r in cancelled.values() if not no_offers(r["reason"]) and failed(r["reason"])]:
            url = f"{BASE}TenderDetailsCancelled.aspx?tid={r['tid']}"
            text = re.sub(r"\s+", " ", BeautifulSoup(c.get(url).text, "lxml").get_text(" ")); time.sleep(0.4)
            m, area = re.search(r"Closing Date/Time : (\d{1,2}/\d{1,2}/\d{4})", text), re.search(r"Local Authorities : (.*?) Tender Category", text)
            closed = datetime.strptime(m[1], "%d/%m/%Y").date().isoformat() if m else None
            if (closed or r["cancelled"]) < "2025": continue
            newer = [(overlap(r["title"], o), f"{w} {t} {o[:90]}") for t, (w, o) in others.items() if int(t) > int(r["tid"]) and similar(r["title"], o)]      # a re-issue always has a higher id
            match = max(newer)[1] if newer else None
            now = save("QLD", "QBuild" + (f", {area[1]} area" if area and area[1].strip() else ""), r["number"], r["title"], closed, r["cancelled"], f"QBuild cancelled this tender. Its notice says: {r['reason']}" if no_offers(r["reason"]) else failed(r["reason"]), r["reason"], url, match, "no_bids" if no_offers(r["reason"]) else "not_awarded")
            print(now, r["number"], "|", r["title"][:80], "|", match or "")
    print(f"{len(cancelled)} cancelled tenders, {len(hits)} with no offers")

if __name__ == "__main__": main()
