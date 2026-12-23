"""Northern Territory Government tenders.

The NT publishes a closing list for every date and region that names each bidder, or says "No Tenders Received".

python -m scout.nt --days 21        # weekly
python -m scout.nt --since 2026-01-01
"""

import argparse
import re
from datetime import date, timedelta

from .common import DATA, FIRST_YEAR, dump, load
from .fetch import Portal
from .portals import clean, save, similar, soup_of

BASE = "https://tendersonline.nt.gov.au"
REGIONS = {
    "7": "East Arnhem",
    "8": "Barkly",
    "9": "Big Rivers",
    "10": "Top End",
    "11": "Darwin, Palmerston, Litchfield",
    "12": "Central Australia",
    "13": "Outside of the NT",
}
NONE = "No Tenders Received"
SALE = re.compile(r"\bdisposal of\b|\bsale of\b|\bdisposal by sale\b", re.I)
TENDER_NUMBER = re.compile(r"(?<!\S)(?=\S*\d)[A-Z][A-Z0-9/.-]{3,}(?!\S)")


def page_text(html):
    soup = soup_of(html)
    for tag in soup(["script", "style"]):
        tag.decompose()
    return clean(soup)


def closing_list(text):
    """[(number, title, bidders)] from one closing list page."""
    if "Details" not in text or "Index" not in text:
        return []
    index, _, details = text.split(" Index ", 1)[1].partition(" Details ")
    blocks = details.split(" Back to list")[0].split(" Tenderers ")
    out = []
    for before, bidders in zip(blocks, blocks[1:], strict=False):
        # Each heading is the tail of the block before it, and also appears in the index at the top of the page.
        starts = (m.start() for m in TENDER_NUMBER.finditer(before))
        start = next((i for i in starts if before[i:] in index), None)
        if start is None:
            raise ValueError(f"could not read heading: {before[-200:]!r}")
        number, _, title = before[start:].partition(" ")
        out.append((number, title.strip(), bidders))
    return out


def later(portal, number, title):
    """Look for the same job listed again. Returns (match or None, best address for this tender).

    The NT re-issues with a letter on the end (T26-1306 becomes T26-1306A), and its search only shows the newest.
    Titles get reworded, so the last few words are tried too.
    """
    tail = " ".join(re.sub(r" for a Period of.*", "", title.split(" - ")[-1]).split()[-4:])
    for where in ("Current", "Closed", "Awarded"):
        for query in (re.sub(r"[A-Z]$", "", number), tail):
            page = soup_of(portal.read(f"/Tender/Search/{where}", params={"titleOrNumber": query}))
            for a in page.find_all("a", href=re.compile(r"^/Tender/Details/\d+")):
                if not similar(title, clean(a)):
                    continue
                found = re.search(r"Tender number (\S+)", page_text(portal.read(a["href"])))
                if found:
                    same = found[1] == number
                    return None if same else f"{where} {found[1]} {clean(a)[:80]}", BASE + a["href"]
    return None, f"{BASE}/Tender/Search/Closed"


def read_day(portal, day, region_id):
    form = {"closingDate": day.strftime("%d/%m/%Y"), "regionId": region_id}
    text = page_text(portal.read("/Tender/ClosingList", "POST", data=form))
    if f"on {day.strftime('%d-%b-%Y')}" not in text:
        raise ValueError(f"unexpected page for {day}, {REGIONS[region_id]}")
    return closing_list(text)


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--since", type=date.fromisoformat, help="first closing date, as YYYY-MM-DD")
    p.add_argument("--days", type=int, default=21)
    args = p.parse_args()
    day = args.since or date.today() - timedelta(args.days)
    found, seen = load(DATA / "nt.json", {}), 0
    with Portal(BASE, pause=0.25) as portal:
        while day <= date.today():
            for region_id, region in REGIONS.items() if day.weekday() < 5 else ():
                for number, title, bidders in read_day(portal, day, region_id):
                    seen += 1
                    if bidders.startswith(NONE):
                        found[number] = {
                            "number": number,
                            "title": title,
                            "closed": day.isoformat(),
                            "region": region,
                            "sale": bool(SALE.search(title)),
                        }
                    elif found.get(number, {}).get("closed", "9") <= day.isoformat():
                        del found[number]  # closed again later, with bidders this time
            day += timedelta(1)
        dump(DATA / "nt.json", found)
        print(f"{seen} tenders seen, {len(found)} on record with no bids")
        for t in found.values():
            if t["sale"] or t["closed"] < str(FIRST_YEAR):
                continue
            match, url = later(portal, t["number"], t["title"])
            status = save(
                state="NT",
                buyer=f"NT Government, {t['region']}",
                number=t["number"],
                title=t["title"],
                closed=t["closed"],
                summary="The Northern Territory Government's closing list for this tender says no tenders were received.",
                quote=NONE,
                url=url,
                verdict="no_bids",
                match=match,
            )
            if status == "review":
                print("CHECK", t["number"], "|", match or "")


if __name__ == "__main__":
    main()
