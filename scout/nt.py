"""Northern Territory Government tenders. The NT publishes an official closing list for every date and region that names
each bidder, or says "No Tenders Received". So this source needs no model at all: the record states the answer.

python -m scout.nt --days 21        # weekly
python -m scout.nt --since 2026-01-01
"""
import argparse, json, re, time
from datetime import date, timedelta
import httpx
from bs4 import BeautifulSoup
from .fetch import UA
from .portals import save, similar
from .scan import DATA

BASE = "https://tendersonline.nt.gov.au"
REGIONS = {"8": "Barkly", "9": "Big Rivers", "12": "Central Australia", "11": "Darwin, Palmerston, Litchfield", "7": "East Arnhem", "13": "Outside of the NT", "10": "Top End"}
NONE = "No Tenders Received"
SALE = re.compile(r"\bdisposal of\b|\bsale of\b|\bdisposal by sale\b", re.I)

def page_text(html):
    s = BeautifulSoup(html, "lxml")
    for x in s(["script", "style"]): x.decompose()
    return re.sub(r"\s+", " ", s.get_text(" ")).strip()

def closing_list(text):
    """[(number, title, bidders text)] from one closing list page."""
    if "Details" not in text or "Index" not in text: return []
    body = text.split(" Index ", 1)[1]
    index, _, details = body.partition(" Details ")
    details = details.split(" Back to list")[0]
    out, blocks = [], details.split(" Tenderers ")
    for i, block in enumerate(blocks[1:]):
        before = blocks[i]
        # The heading is the tail of the previous block. Its number also starts an entry in the index at the top of the page.
        best = None
        for m in re.finditer(r"(?<!\S)(?=\S*\d)[A-Z][A-Z0-9/.-]{3,}(?!\S)", before):
            if before[m.start():] in index: best = m; break
        if best is None: raise ValueError(f"could not read heading: {before[-200:]!r}")
        number, _, title = before[best.start():].partition(" ")
        out.append((number, title.strip(), block))
    return out

def later(c, number, title):
    """The same job listed again. The NT re-issues with a letter on the end (T26-1306 becomes T26-1306A), and search only shows the newest."""
    for where in ("Current", "Closed", "Awarded"):
        tail = re.sub(r" for a Period of.*", "", title.split(" - ")[-1]).split()[-4:]      # titles get reworded, so also try their last few words
        for q in (re.sub(r"[A-Z]$", "", number), " ".join(tail)):
            r = c.get(f"{BASE}/Tender/Search/{where}", params={"titleOrNumber": q}); r.raise_for_status(); time.sleep(0.25)
            for a in BeautifulSoup(r.text, "lxml").find_all("a", href=re.compile(r"/Tender/Details/\d+")):
                t = a.get_text(" ", strip=True)
                if not similar(title, t): continue
                page = page_text(c.get(BASE + a["href"]).text); n = re.search(r"Tender number (\S+)", page)
                if n and n[1] != number: return f"{where} {n[1]} {t[:80]}", BASE + a["href"]
                if n: return None, BASE + a["href"]
    return None, BASE + "/Tender/Search/Closed"

def main():
    a = argparse.ArgumentParser(); a.add_argument("--since"); a.add_argument("--days", type=int, default=21); a = a.parse_args()
    day, today = date.fromisoformat(a.since) if a.since else date.today() - timedelta(a.days), date.today()
    path = DATA / "nt.json"; found = json.loads(path.read_text()) if path.exists() else {}
    seen = bids = 0
    with httpx.Client(headers={"User-Agent": UA}, follow_redirects=True, timeout=60) as c:
        while day <= today:
            for rid, region in REGIONS.items() if day.weekday() < 5 else ():
                r = c.post(BASE + "/Tender/ClosingList", data={"closingDate": day.strftime("%d/%m/%Y"), "regionId": rid}); r.raise_for_status(); time.sleep(0.25)
                text = page_text(r.text)
                if f"on {day.strftime('%d-%b-%Y')}" not in text: raise ValueError(f"unexpected page for {day} {region}")
                for number, title, bidders in closing_list(text):
                    seen += 1
                    if bidders.startswith(NONE): found[number] = {"number": number, "title": title, "closed": day.isoformat(), "region": region, "sale": bool(SALE.search(title))}
                    else: bids += 1; found.pop(number, None) if number in found and found[number]["closed"] <= day.isoformat() else None
            day += timedelta(1)
            if day.day == 1 or day > today: print(day, "tenders seen", seen, "| with bidders", bids, "| none", seen - bids, flush=True); path.write_text(json.dumps(found, indent=1))
        for f in found.values():
            if f["sale"] or f["closed"] < "2025": continue
            match, url = later(c, f["number"], f["title"])
            print(save("NT", f"NT Government, {f['region']}", f["number"], f["title"], f["closed"], None, "The Northern Territory Government's closing list for this tender says no tenders were received.", NONE, url, match), f["number"], "|", match or "")

if __name__ == "__main__": main()
